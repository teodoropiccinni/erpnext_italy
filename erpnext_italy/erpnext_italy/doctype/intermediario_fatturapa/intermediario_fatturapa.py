import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

from erpnext_italy.einvoice import is_italian
from erpnext_italy.intermediari import IntermediariFatturaPA
from erpnext_italy.intermediari.schedule import AT_TIMES, EVERY_HOURS, WEEKDAYS, WEEKLY, next_read, parse_times


class IntermediarioFatturaPA(Document):
	def validate(self):
		if not is_italian(self.company):
			frappe.throw(_("Company {0} is not Italian.").format(self.company))
		if not self.tax_id:
			frappe.throw(_("Set the Tax ID on Company {0}.").format(self.company))
		self.validate_sender()
		self.validate_schedule()
		old = self.get_doc_before_save()
		if old and any(
			self.get(f) != old.get(f) for f in ("provider", "environment", "username", "aoo_uid", "uo_uid")
		):
			# they belong to the account used before
			self.reception_subscription = self.transmission_subscription = None

	def validate_sender(self):
		if not (self.enabled and self.use_for_sending):
			return
		other = frappe.db.get_value(
			self.doctype,
			{"company": self.company, "enabled": 1, "use_for_sending": 1, "name": ["!=", self.name]},
		)
		if other:
			frappe.throw(_("{0} already sends the invoices of this company.").format(other))

	def validate_schedule(self):
		if self.read_schedule == EVERY_HOURS and not 1 <= cint(self.read_every_hours) <= 24:
			frappe.throw(_("Hours Between Reads must be from 1 to 24."))
		if self.read_schedule == WEEKLY and self.read_weekday not in WEEKDAYS:
			frappe.throw(_("Choose the Day of the Week."))
		if self.read_schedule in (AT_TIMES, WEEKLY):
			self.read_times = ", ".join(t.strftime("%H:%M") for t in parse_times(self.read_times))
		fields = ("enabled", "read_schedule", "read_every_hours", "read_weekday", "read_times", "read_skip_weekends")
		if self.is_new() or any(self.has_value_changed(f) for f in fields):
			self.next_read = next_read(self, now_datetime())

	def on_update(self):
		IntermediariFatturaPA.for_settings(self).clear_token()

	@frappe.whitelist(methods=["POST"])
	def test_connection(self):
		self.check_permission("write")
		return IntermediariFatturaPA.for_settings(self).test()

	@frappe.whitelist(methods=["POST"])
	def download(self, direction: str):
		self.check_permission("write")
		if direction not in ("Incoming", "Outgoing"):
			frappe.throw(_("Invalid direction."))
		frappe.enqueue(
			"erpnext_italy.sdi.download",
			queue="long",
			timeout=3600,
			job_id=f"sdi-download-{self.name}-{direction}",
			deduplicate=True,
			name=self.name,
			direction=direction,
			user=frappe.session.user,
		)

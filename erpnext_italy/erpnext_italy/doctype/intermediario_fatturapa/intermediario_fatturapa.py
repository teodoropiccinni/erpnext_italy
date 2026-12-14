import frappe
from frappe import _
from frappe.model.document import Document

from erpnext_italy.einvoice import is_italian
from erpnext_italy.intermediari import IntermediariFatturaPA


class IntermediarioFatturaPA(Document):
	def validate(self):
		if not is_italian(self.company):
			frappe.throw(_("Company {0} is not Italian.").format(self.company))
		if not self.tax_id:
			frappe.throw(_("Set the Tax ID on Company {0}.").format(self.company))
		old = self.get_doc_before_save()
		if old and any(
			self.get(f) != old.get(f) for f in ("provider", "environment", "username", "aoo_uid", "uo_uid")
		):
			# they belong to the account used before
			self.reception_subscription = self.transmission_subscription = None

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
			company=self.company,
			direction=direction,
			user=frappe.session.user,
		)

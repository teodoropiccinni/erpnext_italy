"""Historical import: invoices issued by a previous system, loaded to keep their history.

A Sales or Purchase Invoice with "Historical Import" set was already issued, sent to SDI
and recorded in the VAT registers by the previous system. ERPNext posts it to the
ledgers and nothing else:

- no FatturaPA XML on submit, from core or from this app, and no SDI progressive number;
- no "Send to SDI" and no "Generate E-Invoice";
- core's e-invoice checks on validate (addresses, fiscal codes, Natura on 0% rows) are
  skipped: old masters often miss data that the XML would need;
- this app's numbering, regime forfettario rows and default bank account are skipped:
  the invoice keeps the name, rows and bank details it was imported with;
- its due dates are the ones it was issued with: core does not hold them to the party's
  Payment Terms Template (they may be later than the template's), only to the posting date.

Only a System Manager can set the flag, and only on a new invoice (set_only_once);
copies, amendments and returns do not inherit it (no_copy).

Core writes its XML on submit unless is_opening is "Yes", and a doc_event cannot be
unregistered. `HistoricalInvoice.on_submit` runs before every doc_event, after the
controller has posted the GL entries with the real value: it marks the invoice as opening
in memory, core's hook returns, and `restore_after_core` (this app's first on_submit
hook, after core's) puts the value back. The database row is written before on_submit,
so the stored value never changes.
"""

import frappe
from frappe import _
from frappe.utils import cint

ROLE = "System Manager"
FIELD = "historical_import"
_SAVED = "historical_is_opening"


def is_historical(doc) -> bool:
	return bool(cint(doc.get(FIELD)))


def check_permission(doc, method=None):
	"""before_validate (Sales and Purchase Invoice): only a System Manager sets the flag."""
	if not is_historical(doc) or ROLE in frappe.get_roles():
		return
	if doc.is_new() or not cint(doc.get_db_value(FIELD)):
		frappe.throw(
			_("Only a {0} can mark an invoice as {1}.").format(_(ROLE), _("Historical Import")),
			frappe.PermissionError,
		)


def validate_regional(doc):
	"""Regional override of validate_regional: core's e-invoice checks, except on history."""
	from erpnext.regional.italy import utils as core

	if is_historical(doc):
		core.set_payment_schedule_swift_number(doc)
		return
	return core.sales_invoice_validate(doc)


class HistoricalDueDate:
	"""Controller extension of Sales and Purchase Invoice: the due dates of the previous system."""

	def validate_due_date(self):
		if not is_historical(self):
			return super().validate_due_date()
		template = self.get("payment_terms_template")
		self.payment_terms_template = None  # core's check without the template: not before posting
		try:
			return super().validate_due_date()
		finally:
			self.payment_terms_template = template


class HistoricalInvoice(HistoricalDueDate):
	"""Controller extension of Sales Invoice: keeps core's e-invoice hook away from history."""

	def on_submit(self):
		super().on_submit()
		if is_historical(self):
			self.flags[_SAVED] = self.get("is_opening")
			self.is_opening = "Yes"


def restore_after_core(doc, method=None):
	"""First on_submit hook of this app: core's hook has seen the invoice as opening."""
	if _SAVED in doc.flags:
		doc.is_opening = doc.flags.pop(_SAVED)

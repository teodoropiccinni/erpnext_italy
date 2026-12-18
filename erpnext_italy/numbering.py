"""Company-specific invoice series: credit notes, and a temporary series for sales invoices.

Company "Separate Numbering for Credit Notes".

When the switch is on, a return of a Sales or Purchase Invoice is named with the
credit note series of its doctype instead of the invoice series. The series is looked
up in the doctype's own options, so it can be changed in Document Naming Settings:
the first one starting with NC- (sales) or NCA- (purchases), else core's "-RET-" one.
"""

import frappe
from frappe.utils import cint, getdate

from erpnext_italy.einvoice import is_italian
from erpnext_italy.historical import is_historical

CREDIT_NOTE_PREFIX = {"Sales Invoice": "NC-", "Purchase Invoice": "NCA-"}
CORE_RETURN_MARK = "-RET-"


def credit_note_series(doctype: str, options) -> str | None:
	options = [option.strip() for option in options or [] if option and option.strip()]
	prefix = CREDIT_NOTE_PREFIX[doctype]
	return next((o for o in options if o.startswith(prefix)), None) or next(
		(o for o in options if CORE_RETURN_MARK in o), None
	)


def temporary_series(doc) -> str | None:
	"""The company's series for the invoices of a year started outside ERPNext."""
	series, until = frappe.get_cached_value(
		"Company", doc.company, ["sales_invoice_series", "sales_invoice_series_until"]
	)
	if series and until and getdate(doc.get("posting_date")) <= getdate(until):
		return series


def invoice_before_insert(doc, method=None):
	"""before_insert: the last event before the document gets its number."""
	# amended and imported documents keep the number of the original
	if (
		doc.get("amended_from")
		or doc.get("original_e_invoice")
		or is_historical(doc)
		or not is_italian(doc.company)
	):
		return
	if not cint(doc.get("is_return")):
		if doc.doctype == "Sales Invoice" and (series := temporary_series(doc)):
			doc.naming_series = series
		return
	if not cint(frappe.get_cached_value("Company", doc.company, "separate_credit_note_series")):
		return
	if series := credit_note_series(doc.doctype, doc.meta.get_naming_series_options()):
		doc.naming_series = series

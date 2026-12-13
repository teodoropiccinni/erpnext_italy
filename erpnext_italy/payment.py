"""Bank details on the Sales Invoice payment schedule.

The e-invoice takes the IBAN (DatiPagamento) from the Bank Account of each payment
schedule row, and nothing in ERPNext fills that field.
"""

import frappe
from frappe.utils import cint

from erpnext_italy.einvoice import is_italian
from erpnext_italy.forfettario import code

BANK_TRANSFER = "MP05"


def needs_default(mode_code, bank_account, bank_account_company, company) -> bool:
	"""Bank transfer rows without an account, or with the account of another company
	(the invoice was copied, or its company changed): never a valid choice."""
	if code(mode_code) != BANK_TRANSFER:
		return False
	return not bank_account or bool(bank_account_company and bank_account_company != company)


def default_bank_account(company: str):
	return frappe.db.get_value(
		"Bank Account",
		dict(company=company, is_company_account=1, is_default=1, disabled=0),
		["name", "bank", "iban", "bank_account_no"],
		as_dict=True,
	)


def sales_invoice_validate(doc, method=None):
	"""Company's default Bank Account on bank transfer rows; a chosen account is kept.

	Runs on validate, not before_validate: the schedule rows are created by the
	controller's validate. fetch_from has already run, so the fetched fields are set here.
	"""
	if cint(doc.get("is_return")) or not is_italian(doc.company):
		return

	account = None
	for row in doc.get("payment_schedule") or []:
		mode_code = row.get("mode_of_payment") and frappe.get_cached_value(
			"Mode of Payment", row.mode_of_payment, "mode_of_payment_code"
		)
		current = row.get("bank_account")
		owner = current and frappe.get_cached_value("Bank Account", current, "company")
		if not needs_default(mode_code, current, owner, doc.company):
			continue

		account = account or default_bank_account(doc.company) or frappe._dict()
		row.bank_account = account.name
		row.bank_account_name = account.bank
		row.bank_account_iban = account.iban
		row.bank_account_no = account.bank_account_no
		row.bank_account_swift_number = (
			frappe.get_cached_value("Bank", account.bank, "swift_number") if account.bank else None
		)

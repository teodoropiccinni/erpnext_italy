"""Ritenuta d'acconto on purchases (the company as sostituto d'imposta).

A company in the ordinary regime that pays professionals withholds 20% of the fee
(art. 25 DPR 600/73) and pays it with F24 (code 1040) by the 16th of the next
month. ERPNext's Tax Withholding Category does the deduction on the Purchase
Invoice; this module creates the category with the Italian rate, net-total basis
(the fee, without VAT), no thresholds, and the company's account 3300602
Erario c/ritenute da versare.

Use: Supplier → Tax Withholding Category = "Ritenuta d'acconto professionisti 20%";
the Purchase Invoice then deducts the ritenuta from the amount payable. Forfettari
are not sostituti d'imposta (art. 1, c. 69, L. 190/2014): no category for them.
"""

import frappe
from frappe import _

from erpnext_italy import constants as c
from erpnext_italy.forfettario import is_forfettario

FROM_DATE = "2000-01-01"
TO_DATE = "2099-12-31"


@frappe.whitelist()
def create_withholding_category(company: str) -> str:
	"""Create or update the 20% category and its account for this company."""
	frappe.has_permission("Tax Withholding Category", "create", throw=True)
	if is_forfettario(frappe.db.get_value("Company", company, "fiscal_regime")):
		frappe.throw(_("Company {0} is in the regime forfettario: it does not withhold tax.").format(company))

	from erpnext_italy.chart import account_by_number

	account = account_by_number(company, c.WITHHOLDING_ACCOUNT)
	if not account:
		frappe.throw(
			_("Company {0} has no account {1} (Erario c/ritenute da versare).").format(company, c.WITHHOLDING_ACCOUNT)
		)

	name = c.WITHHOLDING_CATEGORY
	doc = (
		frappe.get_doc("Tax Withholding Category", name)
		if frappe.db.exists("Tax Withholding Category", name)
		else frappe.new_doc("Tax Withholding Category")
	)
	if doc.is_new():
		doc.name = name  # the DocType is named by prompt
	doc.category_name = name
	doc.tax_deduction_basis = "Net Total"
	doc.round_off_tax_amount = 0
	doc.tax_on_excess_amount = 0
	doc.disable_cumulative_threshold = 1
	doc.disable_transaction_threshold = 1
	if not doc.get("rates"):
		doc.append(
			"rates",
			dict(from_date=FROM_DATE, to_date=TO_DATE, tax_withholding_rate=c.WITHHOLDING_RATE),
		)
	rows = [row for row in doc.get("accounts") or [] if row.company == company]
	if rows:
		rows[0].account = account
	else:
		doc.append("accounts", dict(company=company, account=account))
	doc.save()
	return doc.name

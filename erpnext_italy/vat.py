"""Ordinary VAT regime (every fiscal regime but RF19): tax templates and split payment.

create_vat_templates builds, from the CEE chart accounts (variant "ordinary_vat"):

- Sales Taxes and Charges Templates: "IVA 22%" (default), 10%, 5%, 4%; "IVA 22% -
  scissione dei pagamenti" for public administrations (art. 17-ter: the VAT row on
  3300609 and an opposite row on 3300610 - two accounts, because ERPNext keys each
  item's tax rate by account - so the customer owes the net and no VAT enters the
  periodic settlement); one 0%
  template per exemption with its Natura and law reference.
- Purchase Taxes and Charges Templates: recoverable VAT at each rate and "Reverse
  charge 22%" (VAT credit and VAT debit rows that cancel out).

On a Sales Invoice the split-payment row sets VAT collectability to "S".
"""

import frappe
from frappe import _
from frappe.utils import flt

from erpnext_italy import constants as c
from erpnext_italy.forfettario import code, is_forfettario

SPLIT_DESCRIPTION = "IVA 22% - scissione dei pagamenti (art. 17-ter)"
SPLIT_COLLECTABILITY = "S-Scissione dei Pagamenti"


def natura_option(natura_code: str) -> str:
	"""'N4' -> 'N4-Esenti' (the full option of Tax Exemption Reason)."""
	return next(n for n in c.NATURA_CODES if code(n) == natura_code)


def vat_accounts(company: str) -> dict[str, str]:
	"""VAT accounts by role: debit, credit, split (VAT row), split_reversal (opposite row)."""
	from erpnext_italy.chart import account_by_number

	numbers = dict(
		debit=c.VAT_DEBIT_ACCOUNT,
		credit=c.VAT_CREDIT_ACCOUNT,
		split=c.SPLIT_VAT_ACCOUNT,
		split_reversal=c.SPLIT_REVERSAL_ACCOUNT,
	)
	accounts = {role: account_by_number(company, number) for role, number in numbers.items()}
	missing = [numbers[role] for role, account in accounts.items() if not account]
	if missing:
		frappe.throw(
			_("Company {0} has no VAT accounts {1}: apply the Italian CEE chart of accounts first.").format(
				company, ", ".join(missing)
			)
		)
	return accounts


def sales_templates(accounts: dict, cost_center: str | None) -> list[tuple[str, list[dict], bool]]:
	"""(title, rows, is_default) for every sales template."""

	def vat(rate, **extra):
		row = dict(
			charge_type="On Net Total",
			account_head=accounts["debit"],
			rate=rate,
			description=f"IVA {rate:g}%",
			cost_center=cost_center,
		)
		row.update(extra)
		return row

	out = [(f"IVA {rate}%", [vat(rate)], rate == c.VAT_STANDARD_RATE) for rate in c.VAT_RATES]
	rate = c.VAT_STANDARD_RATE
	out.append(
		(
			f"IVA {rate}% - scissione dei pagamenti",
			[
				vat(rate, account_head=accounts["split"]),
				vat(
					-rate,
					account_head=accounts["split_reversal"],
					description=SPLIT_DESCRIPTION,
					tax_exemption_law=c.SPLIT_PAYMENT_LAW,
				),
			],
			False,
		)
	)
	for title, natura, law in c.VAT_ZERO_RATE_SALES:
		out.append(
			(
				title,
				[
					vat(
						0,
						description=f"{title} ({natura})",
						tax_exemption_reason=natura_option(natura),
						tax_exemption_law=law,
					)
				],
				False,
			)
		)
	return out


def purchase_templates(accounts: dict, cost_center: str | None) -> list[tuple[str, list[dict], bool]]:
	debit, credit = accounts["debit"], accounts["credit"]

	def row(account, rate, description, add_deduct="Add"):
		return dict(
			category="Total",
			add_deduct_tax=add_deduct,
			charge_type="On Net Total",
			account_head=account,
			rate=rate,
			description=description,
			cost_center=cost_center,
		)

	out = [
		(f"IVA {rate}% su acquisti", [row(credit, rate, f"IVA {rate}% detraibile")], rate == c.VAT_STANDARD_RATE)
		for rate in c.VAT_RATES
	]
	rate = c.VAT_STANDARD_RATE
	out.append(
		(
			f"Reverse charge {rate}%",
			[
				row(credit, rate, f"IVA {rate}% reverse charge - detraibile"),
				row(debit, rate, f"IVA {rate}% reverse charge - a debito", add_deduct="Deduct"),
			],
			False,
		)
	)
	return out


def _upsert(doctype: str, company: str, title: str, rows: list[dict], is_default: bool) -> str:
	name = frappe.db.get_value(doctype, {"title": title, "company": company}, "name")
	doc = frappe.get_doc(doctype, name) if name else frappe.new_doc(doctype)
	doc.title = title
	doc.company = company
	doc.is_default = 1 if is_default else 0
	doc.set("taxes", [])
	for row in rows:
		doc.append("taxes", row)
	doc.save()
	return doc.name


@frappe.whitelist()
def create_vat_templates(company: str) -> list[str]:
	"""Create or refresh the Italian VAT templates of an ordinary-regime company."""
	frappe.has_permission("Sales Taxes and Charges Template", "create", throw=True)
	frappe.has_permission("Purchase Taxes and Charges Template", "create", throw=True)
	settings = frappe.get_doc("Company", company)
	if is_forfettario(settings.get("fiscal_regime")):
		frappe.throw(_("Company {0} is in the regime forfettario: it does not charge VAT.").format(company))

	accounts = vat_accounts(company)
	cost_center = settings.get("cost_center")
	names = [
		_upsert("Sales Taxes and Charges Template", company, title, rows, default)
		for title, rows, default in sales_templates(accounts, cost_center)
	]
	names += [
		_upsert("Purchase Taxes and Charges Template", company, title, rows, default)
		for title, rows, default in purchase_templates(accounts, cost_center)
	]
	return names


def is_split_payment(doc) -> bool:
	return any(flt(row.rate) < 0 and row.charge_type == "On Net Total" for row in doc.get("taxes") or [])


def sales_invoice_before_validate(doc, method=None):
	"""Split payment template -> VAT collectability S (EsigibilitaIVA in the e-invoice)."""
	if doc.get("is_opening") == "Yes":
		return
	if is_forfettario(frappe.get_cached_value("Company", doc.company, "fiscal_regime")):
		return
	if is_split_payment(doc):
		doc.vat_collectability = SPLIT_COLLECTABILITY
	elif code(doc.get("vat_collectability")) == "S":
		doc.vat_collectability = frappe.get_cached_value("Company", doc.company, "vat_collectability") or "I-Immediata"
		if code(doc.vat_collectability) == "S":
			doc.vat_collectability = "I-Immediata"

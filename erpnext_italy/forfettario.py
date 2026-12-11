"""Regime forfettario (RF19): Company configurator and Sales Invoice automation.

Company: the "Regime Forfettario" section (setup.py) holds every parameter;
validate_company checks it, create_tax_template builds the Sales Taxes and
Charges Template from it.

Sales Invoice of an RF19 company (before_validate): adds the rivalsa row and
the 0% VAT row with the Natura, adds or removes the stamp duty row, and puts
the legal wording in the terms. before_submit warns when the year's revenue
goes over the limit.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from erpnext_italy import constants as c

BOLLO_DESCRIPTION = "Imposta di bollo"
VAT_ROW_DESCRIPTION = "IVA 0% - regime forfettario"
RIVALSA_DESCRIPTION = "Rivalsa INPS"


# ---------- pure helpers (no database) ----------


def code(value: str | None) -> str:
	"""'RF19-Regime forfettario …' -> 'RF19'."""
	return (value or "").split("-", 1)[0].strip()


def is_forfettario(fiscal_regime: str | None) -> bool:
	return code(fiscal_regime) == c.FORFETTARIO_REGIME


def coefficient_for_ateco(ateco: str | None) -> tuple[int, str] | None:
	"""Coefficiente di redditività for an ATECO code, None if the code is unusable."""
	digits = re.sub(r"\D", "", ateco or "")
	if len(digits) < 2:
		return None
	for prefixes, coefficient, group in c.ATECO_COEFFICIENTS:
		if digits.startswith(prefixes):
			return coefficient, group
	return c.ATECO_DEFAULT_COEFFICIENT


def reduced_rate_allowed(start_year: int, year: int) -> bool:
	"""5% applies to the start year and the following four."""
	return bool(start_year) and start_year <= year < start_year + c.FORFETTARIO_REDUCED_RATE_YEARS


def bollo_due(amount_without_vat: float, threshold: float) -> bool:
	"""Stamp duty is due when the amount not subject to VAT exceeds the threshold."""
	return flt(amount_without_vat, 2) > flt(threshold, 2)


# ---------- Company ----------


def validate_company(doc, method=None):
	if not is_forfettario(doc.get("fiscal_regime")):
		return

	if doc.get("legal_form") and code(doc.legal_form) not in c.NATURAL_PERSON_LEGAL_FORMS:
		frappe.throw(
			_("The regime forfettario is only for natural persons: set Legal Form to {0}.").format(
				_(" or ").join(f for f in c.LEGAL_FORMS if code(f) in c.NATURAL_PERSON_LEGAL_FORMS)
			),
			title=_("Regime Forfettario"),
		)

	if doc.get("ateco_code") and not doc.get("forfettario_coefficient"):
		found = coefficient_for_ateco(doc.ateco_code)
		if found:
			doc.forfettario_coefficient = found[0]
			frappe.msgprint(
				_("Profitability coefficient set to {0}% ({1}).").format(found[0], found[1]),
				alert=True,
			)

	year = getdate(nowdate()).year
	if doc.get("forfettario_rate") == "5" and doc.get("forfettario_start_year"):
		if not reduced_rate_allowed(cint(doc.forfettario_start_year), year):
			frappe.msgprint(
				_("The 5% rate applies only to the first five years of activity (from {0}): check it.").format(
					doc.forfettario_start_year
				),
				indicator="orange",
				title=_("Regime Forfettario"),
			)

	for fieldname in ("forfettario_vat_account", "rivalsa_account", "bollo_account"):
		account = doc.get(fieldname)
		if account and frappe.db.get_value("Account", account, "company") != doc.name:
			frappe.throw(
				_("{0}: account {1} does not belong to company {2}.").format(
					_(doc.meta.get_label(fieldname)), account, doc.name
				)
			)

	if doc.get("forfettario_law_reference") and len(doc.forfettario_law_reference) > 100:
		frappe.throw(_("Law Reference can be at most 100 characters (FatturaPA RiferimentoNormativo)."))


@frappe.whitelist()
def create_tax_template(company: str) -> str:
	"""Create or refresh "Regime forfettario - <abbr>" from the Company settings."""
	frappe.has_permission("Sales Taxes and Charges Template", "create", throw=True)
	settings = frappe.get_doc("Company", company)
	if not is_forfettario(settings.get("fiscal_regime")):
		frappe.throw(_("Company {0} is not in the regime forfettario (RF19).").format(company))
	if not settings.get("forfettario_vat_account"):
		frappe.throw(_("Set the VAT Account for the 0% Row in the Regime Forfettario section first."))

	title = "Regime forfettario"
	name = frappe.db.get_value(
		"Sales Taxes and Charges Template", {"title": title, "company": company}, "name"
	)
	template = (
		frappe.get_doc("Sales Taxes and Charges Template", name)
		if name
		else frappe.new_doc("Sales Taxes and Charges Template")
	)
	template.title = title
	template.company = company
	template.set("taxes", [])
	for row in tax_rows(settings):
		template.append("taxes", row)
	template.save()
	return template.name


def tax_rows(settings) -> list[dict]:
	"""Rivalsa (when enabled) and the 0% VAT row carrying the Natura."""
	rows = []
	if settings.get("rivalsa_enabled") and settings.get("rivalsa_account"):
		rows.append(
			dict(
				charge_type="On Net Total",
				account_head=settings.rivalsa_account,
				description=f"{RIVALSA_DESCRIPTION} {flt(settings.rivalsa_rate):g}%",
				rate=flt(settings.rivalsa_rate),
			)
		)
	rows.append(
		dict(
			charge_type="On Net Total",
			account_head=settings.forfettario_vat_account,
			description=VAT_ROW_DESCRIPTION,
			rate=0,
			tax_exemption_reason=settings.get("forfettario_natura") or c.NATURA_FORFETTARIO,
			tax_exemption_law=settings.get("forfettario_law_reference") or c.FORFETTARIO_LAW_REFERENCE,
		)
	)
	return rows


# ---------- Sales Invoice ----------


def get_settings(company: str):
	settings = frappe.get_cached_doc("Company", company)
	return settings if is_forfettario(settings.get("fiscal_regime")) else None


def sales_invoice_before_validate(doc, method=None):
	if doc.get("is_opening") == "Yes":
		return
	settings = get_settings(doc.company)
	if not settings:
		return

	ensure_tax_rows(doc, settings)
	apply_bollo(doc, settings)
	add_invoice_note(doc, settings)


def ensure_tax_rows(doc, settings):
	"""Add the rivalsa and 0% VAT rows when the invoice lacks them; drop other VAT."""
	present = {row.account_head for row in doc.get("taxes") or []}
	for row in tax_rows(settings):
		if row["account_head"] not in present:
			doc.append("taxes", row)

	for row in doc.get("taxes") or []:
		if row.account_head == settings.get("forfettario_vat_account") and row.charge_type != "Actual":
			if flt(row.rate):
				frappe.throw(
					_("Row {0}: invoices in the regime forfettario carry no VAT (rate must be 0).").format(row.idx)
				)
			row.tax_exemption_reason = row.tax_exemption_reason or settings.get("forfettario_natura")
			row.tax_exemption_law = row.tax_exemption_law or settings.get("forfettario_law_reference")


def apply_bollo(doc, settings):
	"""Add, update or remove the stamp duty row charged to the customer."""
	if not (settings.get("bollo_auto") and settings.get("bollo_account")):
		return

	account = settings.bollo_account
	rows = [r for r in doc.get("taxes") or [] if r.account_head == account and r.charge_type == "Actual"]
	for row in rows:
		doc.remove(row)

	doc.calculate_taxes_and_totals()
	# everything on a forfettario invoice is outside VAT: net + rivalsa
	amount_without_vat = abs(flt(doc.grand_total))

	due = bollo_due(amount_without_vat, settings.bollo_threshold or c.BOLLO_THRESHOLD)
	if due and settings.get("bollo_charged_to_customer"):
		amount = flt(settings.bollo_amount) or c.BOLLO_AMOUNT
		doc.append(
			"taxes",
			dict(
				charge_type="Actual",
				account_head=account,
				description=BOLLO_DESCRIPTION,
				# returns carry Actual charges with the opposite sign
				tax_amount=-amount if doc.get("is_return") else amount,
			),
		)
	for i, row in enumerate(doc.taxes, start=1):
		row.idx = i


def add_invoice_note(doc, settings):
	note = (settings.get("forfettario_invoice_note") or "").strip()
	if note and note not in (doc.get("terms") or ""):
		doc.terms = f"{doc.terms}<p>{note}</p>" if doc.get("terms") else f"<p>{note}</p>"


def sales_invoice_before_submit(doc, method=None):
	settings = get_settings(doc.company)
	if not settings or doc.get("is_return"):
		return

	limit = flt(settings.get("forfettario_revenue_limit")) or c.FORFETTARIO_REVENUE_LIMIT
	year = getdate(doc.posting_date).year
	invoiced = flt(
		frappe.db.sql(
			"""select coalesce(sum(base_net_total), 0) from `tabSales Invoice`
			where company = %s and docstatus = 1 and year(posting_date) = %s and name != %s""",
			(doc.company, year, doc.name),
		)[0][0]
	)
	total = invoiced + flt(doc.base_net_total)
	if total > c.FORFETTARIO_IMMEDIATE_EXIT:
		frappe.msgprint(
			_(
				"Revenue invoiced in {0} reaches {1}, over 100,000: the regime forfettario ends with this "
				"invoice and VAT applies from it (art. 1, c. 71, L. 190/2014)."
			).format(year, frappe.format(total, "Currency")),
			indicator="red",
			title=_("Regime Forfettario"),
		)
	elif total > limit:
		frappe.msgprint(
			_("Revenue invoiced in {0} reaches {1}, over the limit of {2}: the regime ends next year.").format(
				year, frappe.format(total, "Currency"), frappe.format(limit, "Currency")
			),
			indicator="orange",
			title=_("Regime Forfettario"),
		)

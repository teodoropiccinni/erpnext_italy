"""Regime forfettario (RF19): Company configurator and Sales Invoice automation.

Company: the "Regime Forfettario" section (setup.py) holds every parameter;
validate_company checks it, create_tax_template builds the Sales Taxes and
Charges Template from it.

Sales Invoice of an RF19 company (before_validate): adds the rivalsa row and
the 0% VAT row with the Natura, adds or removes the stamp duty row, and puts
the legal wording in the terms. A Quotation gets the same rows when the
company enables "Apply Rivalsa and Stamp Duty on Quotations". before_submit warns when the year's revenue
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

	validate_activities(doc)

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


def validate_activities(doc):
	"""Activities table: coefficients, one primary, an income account each.

	With ATECO codes in different coefficient groups the taxable income is
	Σ revenue(activity) × coefficient(activity) (art. 1, c. 64, L. 190/2014), so
	each activity's revenue goes to its own income account. The primary row
	feeds ateco_code / forfettario_coefficient and the default income account.
	"""
	rows = doc.get("forfettario_activities") or []
	if not rows:
		return

	codes = [r.ateco_code.strip() for r in rows]
	if len(codes) != len(set(codes)):
		frappe.throw(_("Each ATECO code can appear only once in Activities."))

	for row in rows:
		row.ateco_code = row.ateco_code.strip()
		if not row.coefficient:
			found = coefficient_for_ateco(row.ateco_code)
			if not found:
				frappe.throw(_("Row {0}: {1} is not a valid ATECO code.").format(row.idx, row.ateco_code))
			row.coefficient = found[0]
		if row.income_account:
			company, root_type, is_group = frappe.db.get_value(
				"Account", row.income_account, ["company", "root_type", "is_group"]
			)
			if company != doc.name or root_type != "Income" or is_group:
				frappe.throw(
					_("Row {0}: the income account must be a ledger (not a group) of type Income of {1}.").format(
						row.idx, doc.name
					)
				)
		elif not doc.is_new():
			row.income_account = create_activity_account(doc, row)

	primary = [r for r in rows if r.is_primary]
	if len(primary) > 1:
		frappe.throw(_("Only one activity can be the primary one."))
	if not primary:
		rows[0].is_primary = 1
		primary = [rows[0]]

	main = primary[0]
	doc.ateco_code = main.ateco_code
	doc.forfettario_coefficient = main.coefficient

	activity_accounts = {r.income_account for r in rows if r.income_account}
	if main.income_account and doc.get("default_income_account") not in activity_accounts:
		doc.default_income_account = main.income_account

	coefficients_by_account: dict[str, set] = {}
	for r in rows:
		if r.income_account:
			coefficients_by_account.setdefault(r.income_account, set()).add(flt(r.coefficient))
	if any(len(v) > 1 for v in coefficients_by_account.values()):
		frappe.throw(_("Activities with different coefficients need different income accounts."))


def create_activity_account(company_doc, row) -> str:
	"""Ledger "Ricavi - <description> (ATECO <code>)" next to the default income account."""
	parent = None
	if company_doc.get("default_income_account"):
		parent = frappe.db.get_value("Account", company_doc.default_income_account, "parent_account")
	if not parent:
		parent = frappe.db.get_value(
			"Account", {"company": company_doc.name, "root_type": "Income", "is_group": 1, "account_number": "411"}
		)
	if not parent:
		frappe.throw(_("Row {0}: set the income account; no income group found to create it in.").format(row.idx))

	parent_number = frappe.db.get_value("Account", parent, "account_number") or ""
	account_number = None
	if parent_number:
		siblings = frappe.get_all(
			"Account",
			filters={"company": company_doc.name, "parent_account": parent},
			pluck="account_number",
		)
		numbers = [int(n) for n in siblings if n and n.isdigit() and n.startswith(parent_number)]
		width = max((len(n) for n in siblings if n), default=len(parent_number) + 2)
		account_number = str(max(numbers, default=int(parent_number) * 10 ** (width - len(parent_number))) + 1)

	label = (row.description or "").strip() or f"attività {row.ateco_code}"
	account = frappe.get_doc(
		dict(
			doctype="Account",
			company=company_doc.name,
			parent_account=parent,
			account_name=f"Ricavi - {label} (ATECO {row.ateco_code})"[:140],
			account_number=account_number,
			account_type="Income Account",
			is_group=0,
		)
	).insert(ignore_permissions=True)
	frappe.msgprint(_("Income account {0} created.").format(account.name), alert=True)
	return account.name


def activity_accounts(company: str) -> dict[str, str]:
	"""income account -> ATECO code for the company's activities."""
	return {
		r.income_account: r.ateco_code
		for r in frappe.get_all(
			"Forfettario Activity",
			filters={"parent": company, "parenttype": "Company", "parentfield": "forfettario_activities"},
			fields=["income_account", "ateco_code"],
		)
		if r.income_account
	}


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
	"""Rivalsa (when enabled) and the 0% VAT row carrying the Natura.

	The rivalsa is income: its row needs a cost center or the GL entry fails on submit.
	"""
	rows = []
	if settings.get("rivalsa_enabled") and settings.get("rivalsa_account"):
		rows.append(
			dict(
				charge_type="On Net Total",
				account_head=settings.rivalsa_account,
				description=f"{RIVALSA_DESCRIPTION} {flt(settings.rivalsa_rate):g}%",
				rate=flt(settings.rivalsa_rate),
				cost_center=settings.get("cost_center"),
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
	# an imported invoice keeps the rows of its original XML
	if doc.get("is_opening") == "Yes" or doc.get("original_e_invoice") or cint(doc.get("historical_import")):
		return
	settings = get_settings(doc.company)
	if not settings:
		return

	ensure_tax_rows(doc, settings)
	apply_bollo(doc, settings)
	add_invoice_note(doc, settings)


def quotation_before_validate(doc, method=None):
	"""The rows of the invoice, so the quotation shows what the customer will pay."""
	settings = get_settings(doc.company)
	if not (settings and settings.get("forfettario_on_quotations")):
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
		if row.account_head == settings.get("rivalsa_account") and not row.get("cost_center"):
			row.cost_center = doc.get("cost_center") or settings.get("cost_center")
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
				cost_center=doc.get("cost_center") or settings.get("cost_center"),
			),
		)
	for i, row in enumerate(doc.taxes, start=1):
		row.idx = i


def plain_text(html: str | None) -> str:
	"""The visible text of an HTML fragment: no tags or entities, whitespace collapsed."""
	from html import unescape

	text = unescape(re.sub(r"<[^>]*>", " ", html or ""))
	return " ".join(text.split())


def has_note(terms: str | None, note: str) -> bool:
	"""Whether the terms already carry the note, however it is split into paragraphs."""
	return plain_text(note) in plain_text(terms)


def add_invoice_note(doc, settings):
	note = (settings.get("forfettario_invoice_note") or "").strip()
	if note and not has_note(doc.get("terms"), note):
		doc.terms = f"{doc.terms}<p>{note}</p>" if doc.get("terms") else f"<p>{note}</p>"


def sales_invoice_before_submit(doc, method=None):
	settings = get_settings(doc.company)
	if not settings:
		return

	accounts = activity_accounts(doc.company)
	if len(set(accounts.values())) > 1:
		stray = [d.idx for d in doc.items if d.income_account not in accounts]
		if stray:
			frappe.msgprint(
				_(
					"Rows {0} post to an income account that is not one of the company's activities: "
					"the revenue cannot be assigned to an ATECO code for the profitability coefficient."
				).format(", ".join(map(str, stray))),
				indicator="orange",
				title=_("Regime Forfettario"),
			)

	if doc.get("is_return"):
		return

	# The invoice counts when it is paid: warn if paying it this year crosses a limit.
	year = getdate(doc.posting_date).year
	warn_revenue_limit(settings, year, collected_in_year(doc.company, year), flt(doc.base_grand_total))


# ---------- revenue limit (cash basis) ----------
# Forfettario income is on a cash basis (art. 1, c. 64, L. 190/2014): fees count
# in the year they are collected, and so does the 85,000 / 100,000 limit. An
# invoice of 2026 paid in 2027 is 2027 revenue.


def collected_in_year(company: str, year: int, exclude_voucher: str | None = None) -> float:
	"""Customer payments received in the year: credits to receivables from payment vouchers."""
	return flt(
		frappe.db.sql(
			"""select coalesce(sum(credit - debit), 0) from `tabGL Entry`
			where company = %s and is_cancelled = 0 and party_type = 'Customer'
			and voucher_type in ('Payment Entry', 'Journal Entry')
			and year(posting_date) = %s and voucher_no != %s""",
			(company, year, exclude_voucher or ""),
		)[0][0]
	)


def warn_revenue_limit(settings, year: int, collected: float, amount: float, *, on_payment: bool = False):
	limit = flt(settings.get("forfettario_revenue_limit")) or c.FORFETTARIO_REVENUE_LIMIT
	total = collected + amount
	if total <= limit:
		return

	if on_payment:
		context = _("Fees collected in {0} reach {1} with this payment").format(
			year, frappe.format(total, "Currency")
		)
	else:
		context = _("Fees collected in {0} are {1}; if this invoice is paid in {0} they reach {2}").format(
			year, frappe.format(collected, "Currency"), frappe.format(total, "Currency")
		)

	if total > c.FORFETTARIO_IMMEDIATE_EXIT:
		frappe.msgprint(
			context
			+ ": "
			+ _(
				"over 100,000, the regime forfettario ends immediately and VAT applies from the invoice "
				"that crosses it (art. 1, c. 71, L. 190/2014)."
			),
			indicator="red",
			title=_("Regime Forfettario"),
		)
	else:
		frappe.msgprint(
			context + ": " + _("over the limit of {0}, the regime ends next year.").format(
				frappe.format(limit, "Currency")
			),
			indicator="orange",
			title=_("Regime Forfettario"),
		)


def payment_entry_before_submit(doc, method=None):
	if doc.payment_type != "Receive" or doc.party_type != "Customer":
		return
	settings = get_settings(doc.company)
	if not settings:
		return
	year = getdate(doc.posting_date).year
	warn_revenue_limit(
		settings,
		year,
		collected_in_year(doc.company, year, exclude_voucher=doc.name),
		flt(doc.base_received_amount),
		on_payment=True,
	)

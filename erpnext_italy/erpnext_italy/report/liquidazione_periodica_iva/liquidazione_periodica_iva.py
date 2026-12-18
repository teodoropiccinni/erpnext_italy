"""Liquidazione periodica IVA: VAT due for a month or quarter, from the GL.

IVA esigibile = movements of the VAT on sales account in the period, IVA detraibile =
movements of the VAT on purchases account, both without the settlement entries (vouchers
that also post to the VAT settlement account). The balance of the settlement account
before the period is the debt or credit carried over. The accounts are the Company's
Italian Tax Accounts; by default 3300605, 1220304 and 3300606 of the CEE chart.
"""

import frappe
from frappe import _
from frappe.utils import cint

from erpnext_italy.chart import missing_roles_error, role_account
from erpnext_italy.tax_reports import period_dates, vat_settlement_rows


def execute(filters=None):
	filters = frappe._dict(filters or {})
	company = filters.get("company")
	if not company:
		frappe.throw(_("Select a Company"))
	year, period = cint(filters.get("year")), cint(filters.get("period"))
	periodicity = filters.get("periodicity") or "Trimestrale"
	try:
		start, end = period_dates(year, periodicity, period)
	except ValueError as e:
		frappe.throw(str(e))

	roles = ("vat_debit_account", "vat_credit_account", "vat_settlement_account", "withholding_account")
	accounts = {role: role_account(company, role) for role in roles}
	if missing := [role for role in roles[:3] if not accounts[role]]:
		frappe.throw(missing_roles_error(company, missing))
	settlement = accounts["vat_settlement_account"]

	vat_debit = -movement(company, accounts["vat_debit_account"], start, end, exclude_with=settlement)
	vat_credit = movement(company, accounts["vat_credit_account"], start, end, exclude_with=settlement)
	carried = -balance_before(company, settlement, start)
	withholding = accounts["withholding_account"]
	withheld = credits(company, withholding, start, end) if withholding else 0.0

	rows = vat_settlement_rows(
		vat_debit,
		vat_credit,
		carried,
		year=year,
		periodicity=periodicity,
		period=period,
		withheld=withheld,
		accounts=accounts,
	)
	columns = [
		dict(fieldname="label", label=_("Voce"), fieldtype="Data", width=380),
		dict(fieldname="amount", label=_("Importo"), fieldtype="Currency", width=150),
		dict(fieldname="note", label=_("Note"), fieldtype="Data", width=360),
	]
	message = _("Periodo {0} - {1}").format(frappe.format(start, "Date"), frappe.format(end, "Date"))
	return columns, rows, message


def movement(company, account, start, end, *, exclude_with=None) -> float:
	"""debit - credit on the account in the period, without vouchers that also hit exclude_with."""
	exclude = ""
	if exclude_with:
		exclude = """AND NOT EXISTS (
			SELECT 1 FROM `tabGL Entry` other
			WHERE other.voucher_type = gle.voucher_type AND other.voucher_no = gle.voucher_no
				AND other.account = %(exclude)s AND other.is_cancelled = 0)"""
	value = frappe.db.sql(
		f"""SELECT COALESCE(SUM(gle.debit - gle.credit), 0) FROM `tabGL Entry` gle
		WHERE gle.company = %(company)s AND gle.account = %(account)s AND gle.is_cancelled = 0
			AND gle.posting_date BETWEEN %(start)s AND %(end)s {exclude}""",
		dict(company=company, account=account, start=start, end=end, exclude=exclude_with),
	)
	return float(value[0][0] or 0)


def balance_before(company, account, start) -> float:
	value = frappe.db.sql(
		"""SELECT COALESCE(SUM(debit - credit), 0) FROM `tabGL Entry`
		WHERE company = %s AND account = %s AND is_cancelled = 0 AND posting_date < %s""",
		(company, account, start),
	)
	return float(value[0][0] or 0)


def credits(company, account, start, end) -> float:
	value = frappe.db.sql(
		"""SELECT COALESCE(SUM(credit - debit), 0) FROM `tabGL Entry`
		WHERE company = %s AND account = %s AND is_cancelled = 0 AND posting_date BETWEEN %s AND %s
			AND voucher_type IN ('Purchase Invoice', 'Payment Entry')""",
		(company, account, start, end),
	)
	return float(value[0][0] or 0)

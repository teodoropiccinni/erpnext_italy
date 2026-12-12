"""Liquidazione periodica IVA: VAT due for a month or quarter, from the GL.

IVA esigibile = movements of 3300605 Erario c/IVA a debito in the period, IVA
detraibile = movements of 1220304 Erario c/IVA a credito, both without the
settlement entries (vouchers that also post to 3300606 Erario c/liquidazione IVA).
The balance of 3300606 before the period is the debt or credit carried over.
"""

import frappe
from frappe import _
from frappe.utils import cint

from erpnext_italy import constants as c
from erpnext_italy.chart import account_by_number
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

	accounts = {
		number: account_by_number(company, number)
		for number in (c.VAT_DEBIT_ACCOUNT, c.VAT_CREDIT_ACCOUNT, c.VAT_SETTLEMENT_ACCOUNT, c.WITHHOLDING_ACCOUNT)
	}
	missing = [n for n in (c.VAT_DEBIT_ACCOUNT, c.VAT_CREDIT_ACCOUNT, c.VAT_SETTLEMENT_ACCOUNT) if not accounts[n]]
	if missing:
		frappe.throw(
			_("Company {0} has no VAT accounts {1}: apply the Italian CEE chart of accounts.").format(
				company, ", ".join(missing)
			)
		)
	settlement = accounts[c.VAT_SETTLEMENT_ACCOUNT]

	vat_debit = -movement(company, accounts[c.VAT_DEBIT_ACCOUNT], start, end, exclude_with=settlement)
	vat_credit = movement(company, accounts[c.VAT_CREDIT_ACCOUNT], start, end, exclude_with=settlement)
	carried = -balance_before(company, settlement, start)
	withheld = credits(company, accounts[c.WITHHOLDING_ACCOUNT], start, end) if accounts[c.WITHHOLDING_ACCOUNT] else 0.0

	rows = vat_settlement_rows(
		vat_debit, vat_credit, carried, year=year, periodicity=periodicity, period=period, withheld=withheld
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

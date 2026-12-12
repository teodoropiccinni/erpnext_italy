"""Stima imposte IRES e IRAP: estimate of a company's income taxes for a year.

Totals by CEE account group (account numbers): income (4), expenses (5) without
income taxes (54), production value (41), production costs (51), IRAP add-backs
(511003 svalutazione crediti, 5112 and 5113 accantonamenti, 51719 and 51720
compensi e contributi amministratori), IRES/IRAP advances paid (1220305,
1220306). Period Closing Vouchers are left out. An estimate: no tax
adjustments, losses carried forward or regional IRAP rates beyond the filter.
"""

import datetime

import frappe
from frappe import _
from frappe.utils import cint, flt

from erpnext_italy.tax_reports import income_tax_rows

IRAP_ADD_BACKS = ("511003", "5112", "5113", "51719", "51720")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	company = filters.get("company")
	if not company:
		frappe.throw(_("Select a Company"))
	year = cint(filters.get("year"))
	start, end = datetime.date(year, 1, 1), datetime.date(year, 12, 31)
	if not frappe.db.exists("Account", {"company": company, "account_number": "41"}):
		frappe.throw(_("Company {0} does not use the Italian CEE chart of accounts.").format(company))

	def total(number, sign):
		return sign * group_balance(company, number, start, end)

	rows = income_tax_rows(
		income=total("4", -1),
		expenses=total("5", 1) - total("54", 1),
		production_value=total("41", -1),
		production_costs=total("51", 1),
		irap_add_backs=sum(total(n, 1) for n in IRAP_ADD_BACKS),
		ires_advances=total("1220305", 1),
		irap_advances=total("1220306", 1),
		ires_rate=flt(filters.get("ires_rate") or 24),
		irap_rate=flt(filters.get("irap_rate") or 3.9),
	)
	columns = [
		dict(fieldname="label", label=_("Voce"), fieldtype="Data", width=360),
		dict(fieldname="amount", label=_("Importo"), fieldtype="Currency", width=150),
		dict(fieldname="note", label=_("Note"), fieldtype="Data", width=420),
	]
	return columns, rows, _("Stima: verificare con il commercialista le variazioni fiscali.")


def group_balance(company, number, start, end) -> float:
	"""debit - credit in the period on the account with this number and everything below it."""
	account = frappe.db.get_value("Account", {"company": company, "account_number": number}, ["lft", "rgt"], as_dict=True)
	if not account:
		return 0.0
	value = frappe.db.sql(
		"""SELECT COALESCE(SUM(gle.debit - gle.credit), 0)
		FROM `tabGL Entry` gle JOIN `tabAccount` a ON a.name = gle.account
		WHERE gle.company = %(company)s AND gle.is_cancelled = 0
			AND gle.voucher_type != 'Period Closing Voucher'
			AND gle.posting_date BETWEEN %(start)s AND %(end)s
			AND a.lft >= %(lft)s AND a.rgt <= %(rgt)s""",
		dict(company=company, start=start, end=end, lft=account.lft, rgt=account.rgt),
	)
	return float(value[0][0] or 0)

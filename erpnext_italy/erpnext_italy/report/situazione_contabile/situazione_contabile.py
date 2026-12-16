"""Situazione contabile a sezioni contrapposte: the trial balance as Italian
accounting programs print it (eBridge, and most others).

Two sections, each with two independent columns:

- Stato patrimoniale: Attività | Passività (patrimonio netto included), balances
  from the beginning up to "To Date".
- Conto economico: Costi | Ricavi, movements between "From Date" and "To Date".

Every account goes on the side of its balance: a debit balance left, a credit
balance right. So a fondo ammortamento (credit balance under an asset group)
is printed among the passività, and a group (mastro, conto) can appear on both
sides with the total of its accounts on that side, as eBridge does.

The result of the period (ricavi - costi) closes both sections: "Utile
d'esercizio" under the passività and under the costi, or "Perdita d'esercizio"
on the other side. Period Closing Vouchers of the period are left out, so the
report reads the same before and after closing the year. Results of earlier
years never closed show on their own line.

Works with any chart; the depth of an account is its distance from the root
(eBridge: 1 mastro, 2 conto, 3 sottoconto).
"""

from itertools import zip_longest

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

BALANCE_SHEET = ("Asset", "Liability", "Equity")
PROFIT_AND_LOSS = ("Expense", "Income")
# side of an account with balance 0 (shown only with "show zero")
ZERO_SIDE = {"Asset": "left", "Expense": "left", "Liability": "right", "Equity": "right", "Income": "right"}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	company = filters.get("company")
	if not company:
		frappe.throw(_("Select a Company"))
	frappe.has_permission("Company", "read", company, throw=True)
	from_date, to_date = getdate(filters.get("from_date")), getdate(filters.get("to_date"))
	if from_date > to_date:
		frappe.throw(_("From Date must be before To Date"))

	accounts = get_accounts(company)
	balances = get_balances(company, from_date, to_date)
	rows, summary = build_report(
		accounts,
		balances,
		max_depth=cint(filters.get("depth")) or None,
		show_zero=cint(filters.get("show_zero")),
		period=(frappe.format(from_date, "Date"), frappe.format(to_date, "Date")),
	)
	return get_columns(), rows, None, None, report_summary(summary)


def get_columns():
	def side(prefix, label):
		return [
			dict(fieldname=f"{prefix}_code", label=_("Code"), fieldtype="Data", width=95),
			dict(fieldname=f"{prefix}_name", label=label, fieldtype="Data", width=290),
			dict(fieldname=f"{prefix}_amount", label=_("Amount"), fieldtype="Float", precision=2, width=130),
		]

	return side("l", _("Attività / Costi")) + side("r", _("Passività / Ricavi"))


def get_accounts(company: str) -> list[dict]:
	return frappe.get_all(
		"Account",
		filters={"company": company},
		fields=["name", "account_number", "account_name", "parent_account", "root_type", "is_group", "lft"],
		order_by="lft",
	)


def get_balances(company: str, from_date, to_date) -> dict[str, float]:
	"""debit - credit per account: balance sheet up to to_date, P&L in the period.

	Period Closing Vouchers dated in the period are left out on both sides.
	"""
	gle = frappe.qb.DocType("GL Entry")
	acc = frappe.qb.DocType("Account")
	from frappe.query_builder.functions import Sum

	query = (
		frappe.qb.from_(gle)
		.join(acc)
		.on(acc.name == gle.account)
		.select(gle.account, Sum(gle.debit - gle.credit).as_("balance"))
		.where(gle.company == company)
		.where(gle.is_cancelled == 0)
		.where(gle.posting_date <= to_date)
		.where(
			(acc.root_type.isin(BALANCE_SHEET))
			| ((acc.root_type.isin(PROFIT_AND_LOSS)) & (gle.posting_date >= from_date))
		)
		.where((gle.voucher_type != "Period Closing Voucher") | (gle.posting_date < from_date))
		.groupby(gle.account)
	)
	return {row.account: flt(row.balance, 2) for row in query.run(as_dict=True)}


def build_report(accounts, balances, *, max_depth=None, show_zero=False, period=("", "")):
	"""Rows of the report and the totals. Pure: accounts in tree order (lft), balances by name."""
	by_name = {a["name"]: a for a in accounts}

	def depth(account):
		d, parent = 0, account.get("parent_account")
		while parent and parent in by_name:
			d += 1
			parent = by_name[parent].get("parent_account")
		return d

	def section(root_types):
		# amount on each side for every account (groups: sum of their accounts on that side)
		amounts = {"left": {}, "right": {}}
		for account in accounts:
			if account.get("is_group") or account.get("root_type") not in root_types:
				continue
			balance = flt(balances.get(account["name"]), 2)
			if balance > 0:
				side = "left"
			elif balance < 0:
				side = "right"
			elif show_zero:
				side = ZERO_SIDE[account["root_type"]]
			else:
				continue
			name = account["name"]
			while name in by_name:
				amounts[side][name] = flt(amounts[side].get(name, 0) + abs(balance), 2)
				name = by_name[name].get("parent_account")

		lines = {"left": [], "right": []}
		totals = {"left": 0.0, "right": 0.0}
		for account in accounts:
			if account.get("root_type") not in root_types:
				continue
			d = depth(account)
			for side in ("left", "right"):
				if account["name"] not in amounts[side]:
					continue
				amount = amounts[side][account["name"]]
				if d == 0:
					totals[side] = flt(totals[side] + amount, 2)
					continue
				if max_depth and d > max_depth:
					continue
				lines[side].append(
					dict(
						code=account.get("account_number") or "",
						name=account.get("account_name") or account["name"],
						amount=amount,
						indent=d - 1,
						bold=1 if account.get("is_group") else 0,
						account=account["name"],
					)
				)
		return lines, totals

	bs_lines, bs_totals = section(BALANCE_SHEET)
	pl_lines, pl_totals = section(PROFIT_AND_LOSS)

	result = flt(pl_totals["right"] - pl_totals["left"], 2)  # profit > 0
	bs_difference = flt(bs_totals["left"] - bs_totals["right"], 2)  # assets - liabilities
	earlier = flt(bs_difference - result, 2)  # results of earlier years never closed

	rows = []
	rows.append(heading(_("STATO PATRIMONIALE dal {0} al {1}").format(*period)))
	rows.append(heading(_("ATTIVITA'"), _("PASSIVITA'")))
	rows.extend(pair_up(bs_lines))
	rows.append(total_row(_("TOTALE ATTIVITA'"), bs_totals["left"], _("TOTALE PASSIVITA'"), bs_totals["right"]))
	if earlier:
		label = _("RISULTATI DI ESERCIZI PRECEDENTI NON CHIUSI")
		rows.append(total_row(label, -earlier, None, None) if earlier < 0 else total_row(None, None, label, earlier))
	if result:
		rows.append(result_row(result, profit_side="right"))
	rows.append({})

	rows.append(heading(_("CONTO ECONOMICO dal {0} al {1}").format(*period)))
	rows.append(heading(_("COSTI"), _("RICAVI")))
	rows.extend(pair_up(pl_lines))
	rows.append(total_row(_("TOTALE COSTI"), pl_totals["left"], _("TOTALE RICAVI"), pl_totals["right"]))
	if result:
		rows.append(result_row(result, profit_side="left"))

	summary = dict(
		assets=bs_totals["left"],
		liabilities=bs_totals["right"],
		costs=pl_totals["left"],
		income=pl_totals["right"],
		result=result,
		earlier=earlier,
	)
	return rows, summary


def pair_up(lines) -> list[dict]:
	rows = []
	for left, right in zip_longest(lines["left"], lines["right"]):
		row = {}
		for prefix, line in (("l", left), ("r", right)):
			if line:
				row.update({f"{prefix}_{k}": v for k, v in line.items()})
		rows.append(row)
	return rows


def heading(left, right=None) -> dict:
	return dict(l_name=left, r_name=right, l_bold=1, r_bold=1, heading=1)


def total_row(l_label, l_amount, r_label, r_amount) -> dict:
	return dict(l_name=l_label, l_amount=l_amount, r_name=r_label, r_amount=r_amount, l_bold=1, r_bold=1, total=1)


def result_row(result: float, profit_side: str) -> dict:
	"""Profit on profit_side, loss on the other one."""
	if result > 0:
		side, label = profit_side, _("UTILE D'ESERCIZIO")
	else:
		side, label = ("left" if profit_side == "right" else "right"), _("PERDITA D'ESERCIZIO")
	prefix = "l" if side == "left" else "r"
	return {f"{prefix}_name": label, f"{prefix}_amount": abs(result), f"{prefix}_bold": 1, "total": 1}


def report_summary(s: dict) -> list[dict]:
	return [
		dict(value=s["assets"], label=_("Totale attività"), datatype="Float", precision=2),
		dict(value=s["liabilities"], label=_("Totale passività"), datatype="Float", precision=2),
		dict(value=s["costs"], label=_("Totale costi"), datatype="Float", precision=2),
		dict(value=s["income"], label=_("Totale ricavi"), datatype="Float", precision=2),
		dict(
			value=abs(s["result"]),
			label=_("Utile d'esercizio") if s["result"] >= 0 else _("Perdita d'esercizio"),
			datatype="Float",
			precision=2,
			indicator="Green" if s["result"] >= 0 else "Red",
		),
	]

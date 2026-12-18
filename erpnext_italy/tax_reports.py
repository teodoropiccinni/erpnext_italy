"""Calculations behind the reports "Liquidazione periodica IVA" and "Stima imposte IRES e IRAP".

Pure functions (amounts in, report rows out) so they can be tested without a
database; the reports read the GL balances by CEE account number.
"""

import calendar
import datetime

from frappe import _
from frappe.utils import flt

# periodic VAT payment (art. 1 DPR 100/98; art. 7 DPR 542/99 for quarterly payers)
VAT_MIN_PAYMENT = 25.82  # below this the amount is carried to the next period
QUARTERLY_INTEREST = 1.0  # % on the quarterly amount due (Q1-Q3)
def neg(value) -> float:
	"""-value without a negative zero."""
	return -flt(value, 2) or 0.0


QUARTER_DUE = {1: "16/05", 2: "20/08", 3: "16/11", 4: "16/03 dell'anno successivo (dichiarazione annuale)"}


def period_dates(year: int, periodicity: str, period: int) -> tuple[datetime.date, datetime.date]:
	if periodicity == "Trimestrale":
		if not 1 <= period <= 4:
			raise ValueError(_("Quarter must be between 1 and 4"))
		first, last = 3 * period - 2, 3 * period
	else:
		if not 1 <= period <= 12:
			raise ValueError(_("Month must be between 1 and 12"))
		first = last = period
	return datetime.date(year, first, 1), datetime.date(year, last, calendar.monthrange(year, last)[1])


def f24_code(periodicity: str, period: int) -> str:
	if periodicity == "Trimestrale":
		return "6099" if period == 4 else f"603{period}"
	return f"60{period:02d}"


def due_date(year: int, periodicity: str, period: int) -> str:
	if periodicity == "Trimestrale":
		return QUARTER_DUE[period] if period == 4 else f"{QUARTER_DUE[period]}/{year}"
	month, y = (period % 12) + 1, year + (period == 12)
	return f"16/{month:02d}/{y}"


DEFAULT_ACCOUNT_NOTES = {
	"vat_debit_account": "3300605 Erario c/IVA a debito",
	"vat_credit_account": "1220304 Erario c/IVA a credito",
	"vat_settlement_account": "3300606 Erario c/liquidazione IVA",
}


def vat_settlement_rows(
	vat_debit: float,
	vat_credit: float,
	carried: float,
	*,
	year: int,
	periodicity: str,
	period: int,
	withheld: float = 0.0,
	accounts: dict | None = None,
) -> list[dict]:
	"""Rows of the periodic VAT settlement.

	carried: balance of Erario c/liquidazione IVA before the period (+ debt still to
	pay, e.g. under 25.82; - credit to carry forward).
	accounts: role -> account (chart.role_account) for the notes; default the CEE accounts.
	"""
	accounts = {**DEFAULT_ACCOUNT_NOTES, **{k: v for k, v in (accounts or {}).items() if v}}
	balance = flt(vat_debit - vat_credit + carried, 2)
	quarterly = periodicity == "Trimestrale"
	interest = flt(balance * QUARTERLY_INTEREST / 100, 2) if quarterly and period < 4 and balance > 0 else 0.0
	due = flt(balance + interest, 2)

	rows = [
		dict(label=_("IVA esigibile (vendite)"), amount=flt(vat_debit, 2), note=accounts["vat_debit_account"]),
		dict(label=_("IVA detraibile (acquisti)"), amount=neg(vat_credit), note=accounts["vat_credit_account"]),
		dict(
			label=_("Debito (+) / credito (-) del periodo precedente"),
			amount=flt(carried, 2),
			note=accounts["vat_settlement_account"],
		),
		dict(label=_("Saldo del periodo"), amount=balance, note="", bold=1),
	]
	if quarterly:
		rows.append(
			dict(
				label=_("Interessi 1% (liquidazione trimestrale)"),
				amount=interest,
				note=_("non dovuti sul IV trimestre") if period == 4 else "",
			)
		)
	if due >= VAT_MIN_PAYMENT:
		note = _("F24 codice {0}, scadenza {1}").format(f24_code(periodicity, period), due_date(year, periodicity, period))
		rows.append(dict(label=_("IVA da versare"), amount=due, note=note, bold=1))
	elif due > 0:
		rows.append(
			dict(
				label=_("IVA da riportare al periodo successivo"),
				amount=due,
				note=_("inferiore a {0}: non si versa").format(VAT_MIN_PAYMENT),
				bold=1,
			)
		)
	elif due < 0:
		rows.append(dict(label=_("Credito IVA da riportare"), amount=neg(due), note="", bold=1))
	else:
		rows.append(dict(label=_("Nessun importo da versare"), amount=0.0, note="", bold=1))

	rows.append(
		dict(
			label=_("Ritenute d'acconto operate nel periodo"),
			amount=flt(withheld, 2),
			note=_("F24 codice 1040, entro il 16 del mese successivo al pagamento"),
		)
	)
	return rows


def income_tax_rows(
	*,
	income: float,
	expenses: float,
	production_value: float,
	production_costs: float,
	irap_add_backs: float,
	ires_advances: float,
	irap_advances: float,
	ires_rate: float = 24.0,
	irap_rate: float = 3.9,
) -> list[dict]:
	"""IRES and IRAP estimate from the year's GL (no tax adjustments).

	income / expenses: totals of the Income and Expense roots, expenses without the
	income taxes (group 54). IRAP base: production value (A) - production costs (B)
	+ costs IRAP does not allow (bad debts, provisions, directors' fees); personnel
	costs are taken as deductible (permanent employees).
	"""
	profit = flt(income - expenses, 2)
	ires_base = max(profit, 0.0)
	ires = flt(ires_base * ires_rate / 100, 2)
	irap_base = max(flt(production_value - production_costs + irap_add_backs, 2), 0.0)
	irap = flt(irap_base * irap_rate / 100, 2)

	return [
		dict(label=_("Ricavi e proventi"), amount=flt(income, 2), note=_("conti 4")),
		dict(label=_("Costi e oneri (escluse imposte sul reddito)"), amount=neg(expenses), note=_("conti 5 meno 54")),
		dict(label=_("Utile (perdita) ante imposte"), amount=profit, note="", bold=1),
		dict(
			label=_("IRES {0}%").format(f"{ires_rate:g}"),
			amount=ires,
			note=_("su {0}, senza variazioni fiscali né perdite pregresse").format(f"{ires_base:.2f}"),
			bold=1,
		),
		dict(label=_("Acconti IRES versati"), amount=neg(ires_advances), note="1220305"),
		dict(label=_("Saldo IRES"), amount=flt(ires - ires_advances, 2), note=_("F24 2003, giugno")),
		dict(label=_("Valore della produzione (A)"), amount=flt(production_value, 2), note=_("conti 41")),
		dict(label=_("Costi della produzione (B)"), amount=neg(production_costs), note=_("conti 51")),
		dict(
			label=_("Costi non deducibili IRAP"),
			amount=flt(irap_add_backs, 2),
			note=_("svalutazione crediti, accantonamenti, compensi e contributi amministratori"),
		),
		dict(
			label=_("IRAP {0}%").format(f"{irap_rate:g}"),
			amount=irap,
			note=_("su {0}; personale a tempo indeterminato considerato deducibile").format(f"{irap_base:.2f}"),
			bold=1,
		),
		dict(label=_("Acconti IRAP versati"), amount=neg(irap_advances), note="1220306"),
		dict(label=_("Saldo IRAP"), amount=flt(irap - irap_advances, 2), note=_("F24 3800, giugno")),
		dict(
			label=_("Acconti per l'anno successivo (IRES + IRAP)"),
			amount=flt(ires + irap, 2),
			note=_("metodo storico 100%: 40% giugno, 60% novembre (50/50 per i soggetti ISA)"),
		),
	]

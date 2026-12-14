"""Invoices the intermediary has (Fattura SDI) against the invoices of ERPNext, both ways.

It reads what was downloaded: run *Download* on the Intermediario FatturaPA first.
"""

import re

import frappe
from frappe import _
from frappe.utils import cstr, flt, formatdate, getdate

from erpnext_italy.einvoice import strip_country
from erpnext_italy.intermediari import NOT_ISSUED

BOTH, CHECK, ONLY_SDI, ONLY_ERP = "In entrambi", "Da controllare", "Solo su SDI", "Solo in ERPNext"
ORDER = (ONLY_SDI, CHECK, ONLY_ERP, BOTH)
TOLERANCE = 0.01
DOCTYPES = {"Vendita": "Sales Invoice", "Acquisto": "Purchase Invoice"}


def key(row: dict, with_party: bool) -> tuple:
	"""Number and year, plus the supplier: two suppliers may use the same number."""
	number = re.sub(r"\s", "", cstr(row.get("number"))).upper()
	tax_id = re.sub(r"\s", "", cstr(row.get("tax_id"))).upper()
	party = strip_country(tax_id, tax_id[:2]) if tax_id[:2].isalpha() and tax_id[2:].isdigit() else tax_id
	return (number, getdate(row["date"]).year if row.get("date") else None, party if with_party else None)


def compare(sdi: list[dict], erp: list[dict], with_party: bool) -> list[dict]:
	"""Rows: number, date, tax_id, total, name (and `linked` on the SDI ones). Pure."""
	by_name = {row["name"]: row for row in erp}
	by_key: dict[tuple, list] = {}
	for row in erp:
		by_key.setdefault(key(row, with_party), []).append(row)

	out, used = [], set()
	for row in sorted(sdi, key=lambda r: not r.get("linked")):
		candidates = [by_name[row["linked"]]] if row.get("linked") in by_name else []
		candidates += by_key.get(key(row, with_party), []) if row.get("number") else []
		match = next((c for c in candidates if c["name"] not in used), None)
		if not match:
			out.append(dict(result=ONLY_SDI, sdi=row, erp=None, notes=[]))
			continue
		used.add(match["name"])
		notes = []
		if row.get("date") and getdate(row["date"]) != getdate(match["date"]):
			notes.append(_("date {0} in ERPNext").format(formatdate(match["date"])))
		if row.get("total") and abs(flt(row["total"]) - flt(match["total"])) > TOLERANCE:
			notes.append(_("total {0} in ERPNext").format(f"{flt(match['total']):.2f}"))
		out.append(dict(result=CHECK if notes else BOTH, sdi=row, erp=match, notes=notes))
	out += [dict(result=ONLY_ERP, sdi=None, erp=row, notes=[]) for row in erp if row["name"] not in used]
	return out


def get_sdi(filters, kind: str) -> list[dict]:
	return frappe.get_all(
		"Fattura SDI",
		filters={
			"company": filters.company,
			"environment": "Production",
			"direction": "Outgoing" if kind == "Vendita" else "Incoming",
			"status": ["not in", NOT_ISSUED],
			"invoice_date": ["between", (filters.from_date, filters.to_date)],
		},
		fields=[
			"name",
			"invoice_number as number",
			"invoice_date as date",
			"party_name as party",
			"party_tax_id as tax_id",
			"invoice_total as total",
			"status",
			"reference_name as linked",
		],
	)


def get_erp(filters, kind: str) -> list[dict]:
	sales = kind == "Vendita"
	rows = frappe.get_all(
		DOCTYPES[kind],
		filters={
			"company": filters.company,
			"docstatus": ["!=", 2],
			"posting_date" if sales else "bill_date": ["between", (filters.from_date, filters.to_date)],
		},
		fields=["name", "docstatus", "grand_total as total"]
		+ (
			["name as number", "posting_date as date", "customer_name as party", "tax_id"]
			if sales
			else ["bill_no as number", "bill_date as date", "supplier_name as party", "supplier"]
		),
	)
	for row in rows:
		if not sales:
			row.tax_id = frappe.get_cached_value("Supplier", row.supplier, "tax_id")
	return rows


def execute(filters=None):
	filters = frappe._dict(filters or {})
	data = []
	for kind, doctype in DOCTYPES.items():
		if filters.kind and filters.kind != kind:
			continue
		# the totals of invoices the user may not read stay hidden
		frappe.has_permission(doctype, "read", throw=True)
		for row in compare(get_sdi(filters, kind), get_erp(filters, kind), with_party=kind == "Acquisto"):
			if filters.result and filters.result != row["result"]:
				continue
			sdi, erp = row["sdi"] or {}, row["erp"] or {}
			source = sdi or erp
			data.append(
				dict(
					result=row["result"],
					kind=kind,
					number=source.get("number"),
					date=source.get("date"),
					party=source.get("party"),
					total=source.get("total"),
					sdi_status=sdi.get("status"),
					record=sdi.get("name"),
					doctype=doctype,
					invoice=erp.get("name"),
					invoice_status=[_("Draft"), _("Submitted")][erp["docstatus"]] if erp else None,
					notes="; ".join(row["notes"]),
				)
			)
	data.sort(key=lambda r: (ORDER.index(r["result"]), r["kind"], cstr(r["date"])))

	colors = {BOTH: "Green", CHECK: "Orange", ONLY_SDI: "Red", ONLY_ERP: "Blue"}
	summary = [
		dict(label=result, value=sum(r["result"] == result for r in data), datatype="Int", indicator=colors[result])
		for result in (BOTH, CHECK, ONLY_SDI, ONLY_ERP)
	]
	return get_columns(), data, get_message(filters), None, summary


def get_message(filters) -> str:
	rows = frappe.get_all(
		"Intermediario FatturaPA",
		filters={"company": filters.company, "last_sync": ["is", "set"]},
		fields=["provider", "last_sync", "sync_from", "last_error"],
	)
	if not rows:
		return _("Nothing downloaded yet: use Download on the Intermediario FatturaPA.")
	return "<br>".join(
		_("{0}: last download {1}, invoices from {2}.").format(
			row.provider, frappe.utils.format_datetime(row.last_sync), formatdate(row.sync_from)
		)
		+ (" ⚠️ " + frappe.utils.escape_html(row.last_error) if row.last_error else "")
		for row in rows
	)


def get_columns():
	def column(fieldname, label, fieldtype="Data", width=120, **extra):
		return dict(fieldname=fieldname, label=label, fieldtype=fieldtype, width=width, **extra)

	return [
		column("result", _("Result"), width=130),
		column("kind", _("Type"), width=80),
		column("number", _("Invoice Number"), width=150),
		column("date", _("Date"), "Date", 100),
		column("party", _("Party"), width=200),
		column("total", _("Total"), "Currency", 110),
		column("sdi_status", _("SDI Status"), width=120),
		column("record", "Fattura SDI", "Link", 120, options="Fattura SDI"),
		column("invoice", _("Invoice"), "Dynamic Link", 160, options="doctype"),
		column("invoice_status", _("Status"), width=100),
		column("notes", _("Notes"), width=260),
	]

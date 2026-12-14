"""Import of sales invoices already issued elsewhere, from their FatturaPA XML.

Used by the DocType Import Sales Invoice. The invoice keeps its original number (as
document name), date and lines, and no new e-invoice is written for it: the custom
field `original_e_invoice` marks it, and the automations of this app skip it.

Only for companies in the regime forfettario: the invoice has no VAT, and the rivalsa
INPS and the stamp duty - often plain lines in the XML - become tax rows on their
accounts, as on the invoices made in ERPNext.
"""

import re

import frappe
from bs4 import BeautifulSoup
from frappe import _
from frappe.utils import cstr, flt, fmt_money, getdate

from erpnext_italy import constants as c
from erpnext_italy.einvoice import strip_country
from erpnext_italy.forfettario import VAT_ROW_DESCRIPTION, get_settings
from erpnext_italy.supplier_import import TOLERANCE, document_total, keep_xml_due_dates

DOCUMENT_TYPES = ("TD01", "TD06", "TD24", "TD25")
HOUR_UNITS = ("H", "HH", "HUR", "ORA", "ORE", "HOUR", "HOURS")
RIVALSA = re.compile(r"\brivalsa\b|gestione separata", re.I)
BOLLO = re.compile(r"\bbollo\b", re.I)
# a rivalsa is 4% of the fee: a bigger line is a fee that only mentions it
RIVALSA_MAX_SHARE = 0.05


def text(node, *path) -> str:
	for tag in path:
		node = node.find(tag) if node else None
	return node.text.strip() if node else ""


# ---------- reading the XML ----------


def parse_party(node) -> dict:
	master = node.find("DatiAnagrafici")
	office = node.find("Sede")
	country = text(master, "IdFiscaleIVA", "IdPaese") or text(office, "Nazione") or "IT"
	street = ", ".join(filter(None, (text(office, "Indirizzo"), text(office, "NumeroCivico"))))
	return dict(
		country=country.upper(),
		vat_code=text(master, "IdFiscaleIVA", "IdCodice"),
		# not find("CodiceFiscale") on the whole node: other blocks have one too
		fiscal_code=text(master, "CodiceFiscale").upper(),
		name=text(master, "Denominazione"),
		first_name=text(master, "Nome"),
		last_name=text(master, "Cognome"),
		address_line1=street,
		pincode=text(office, "CAP"),
		city=text(office, "Comune"),
		province=text(office, "Provincia").upper(),
		address_country=(text(office, "Nazione") or country).upper(),
	)


def parse_line(node) -> dict:
	qty = flt(text(node, "Quantita")) or 1
	total = flt(text(node, "PrezzoTotale"))
	discounts = node.find_all("ScontoMaggiorazione")
	discount = 0
	if len(discounts) == 1 and text(discounts[0], "Tipo") == "SC":
		discount = flt(text(discounts[0], "Percentuale"))
	return dict(
		description=text(node, "Descrizione"),
		qty=qty,
		uom=text(node, "UnitaMisura"),
		price=flt(text(node, "PrezzoUnitario")),
		discount=discount,
		total=total,
		vat_rate=flt(text(node, "AliquotaIVA")),
	)


def split_lines(lines: list[dict], bollo_amount: float) -> tuple[list[dict], float, float]:
	"""Fees, rivalsa and stamp duty. Lines worth 0 are added to the line before."""
	fees, notes, rivalsa, bollo = [], [], 0.0, 0.0
	whole = sum(line["total"] for line in lines)
	for line in lines:
		if not line["total"]:
			notes.append(line["description"])
		elif BOLLO.search(line["description"]) and line["total"] <= max(bollo_amount, c.BOLLO_AMOUNT):
			bollo += line["total"]
		elif RIVALSA.search(line["description"]) and line["total"] <= whole * RIVALSA_MAX_SHARE:
			rivalsa += line["total"]
		else:
			fees.append(dict(line))
		if fees and notes:
			fees[-1]["description"] = "\n".join([fees[-1]["description"], *notes])
			notes = []
	return fees, flt(rivalsa, 2), flt(bollo, 2)


def parse_invoices(xml: str) -> list[dict]:
	"""One dict per FatturaElettronicaBody."""
	soup = BeautifulSoup(xml, "xml")
	seller, buyer = soup.find("CedentePrestatore"), soup.find("CessionarioCommittente")
	if not (seller and buyer):
		return []
	recipient = text(soup, "DatiTrasmissione", "CodiceDestinatario")
	pec = text(soup, "DatiTrasmissione", "PECDestinatario")

	invoices = []
	for body in soup.find_all("FatturaElettronicaBody"):
		head = body.find("DatiGeneraliDocumento")
		lines = [parse_line(node) for node in body.find_all("DettaglioLinee")]
		fees, rivalsa, bollo = split_lines(lines, flt(text(head, "DatiBollo", "ImportoBollo")))
		rivalsa += sum(flt(text(n, "ImportoContributoCassa")) for n in head.find_all("DatiCassaPrevidenziale"))
		invoices.append(
			dict(
				seller=parse_party(seller),
				buyer=parse_party(buyer) | dict(recipient_code=recipient, pec=pec),
				type=text(head, "TipoDocumento"),
				currency=text(head, "Divisa") or "EUR",
				date=text(head, "Data"),
				number=text(head, "Numero"),
				note=" ".join(node.text.strip() for node in head.find_all("Causale", recursive=False)),
				fees=fees,
				rivalsa=flt(rivalsa, 2),
				bollo=bollo,
				has_vat=any(line["vat_rate"] for line in lines),
				total=document_total(body),
				payments=[
					dict(
						mode=text(node, "ModalitaPagamento"),
						due_date=text(node, "DataScadenzaPagamento"),
						amount=flt(text(node, "ImportoPagamento")),
					)
					for node in body.find_all("DettaglioPagamento")
				],
			)
		)
	return invoices


# ---------- customer ----------


def _plain(value) -> str:
	return re.sub(r"[^a-z0-9]", "", cstr(value).lower())


def country_name(code_: str) -> str:
	name = frappe.db.get_value("Country", {"code": code_.lower()})
	if not name:
		frappe.throw(_("Country code {0} not found.").format(code_))
	return name


def get_customer(buyer: dict, customer_group: str, territory: str) -> str:
	if code_ := buyer["vat_code"]:
		if name := frappe.db.get_value("Customer", {"tax_id": ["in", [code_, buyer["country"] + code_]]}):
			return name
	elif buyer["fiscal_code"]:
		if name := frappe.db.get_value("Customer", {"fiscal_code": buyer["fiscal_code"]}):
			return name

	customer = frappe.new_doc("Customer")
	customer.update(
		dict(
			customer_name=buyer["name"] or f"{buyer['first_name']} {buyer['last_name']}".strip(),
			customer_type="Company" if buyer["name"] else "Individual",
			customer_group=customer_group,
			territory=territory,
			tax_id=(code_ if buyer["country"] == "IT" else buyer["country"] + code_) if code_ else None,
			fiscal_code=buyer["fiscal_code"],
			recipient_code=buyer["recipient_code"],
			pec=buyer["pec"],
			italy_customer_first_name=buyer["first_name"],
			italy_customer_last_name=buyer["last_name"],
		)
	)
	return customer.insert().name


def get_address(customer: str, buyer: dict) -> str:
	for name in frappe.get_all(
		"Address",
		filters=[["Dynamic Link", "link_doctype", "=", "Customer"], ["Dynamic Link", "link_name", "=", customer]],
		pluck="name",
	):
		address = frappe.get_cached_doc("Address", name)
		street = _plain(f"{address.address_line1}{address.address_line2 or ''}")
		if address.pincode == buyer["pincode"] and street == _plain(buyer["address_line1"]):
			return name

	address = frappe.get_doc(
		dict(
			doctype="Address",
			address_title=customer,
			address_type="Billing",
			address_line1=buyer["address_line1"],
			city=buyer["city"],
			pincode=buyer["pincode"],
			state=buyer["province"],
			state_code=buyer["province"],
			country=country_name(buyer["address_country"]),
			country_code=buyer["address_country"],
			links=[dict(link_doctype="Customer", link_name=customer)],
		)
	)
	return address.insert().name


# ---------- invoice ----------


def get_uom(unit: str, item_uom: str) -> str:
	if not unit:
		return item_uom
	if unit.upper().strip(".") in HOUR_UNITS and frappe.db.exists("UOM", "Hour"):
		return "Hour"
	return frappe.db.get_value("UOM", {"uom_name": unit}) or item_uom


def check(data: dict, company) -> None:
	if data["seller"]["vat_code"] != strip_country(company.tax_id, "IT"):
		frappe.throw(
			_("The seller of this invoice is {0}, not {1}.").format(
				f"{data['seller']['name']} ({data['seller']['vat_code']})", company.name
			)
		)
	if data["type"] not in DOCUMENT_TYPES:
		frappe.throw(_("Document type {0} is not handled: enter it by hand.").format(data["type"]))
	if not data["number"] or not data["date"]:
		frappe.throw(_("The XML has no invoice number or date."))
	if data["has_vat"]:
		frappe.throw(_("The invoice has VAT: only invoices in the regime forfettario can be imported."))
	if not data["fees"]:
		frappe.throw(_("The invoice has no lines with an amount."))
	if frappe.db.exists("Sales Invoice", data["number"]):
		owner = frappe.db.get_value("Sales Invoice", data["number"], "company")
		frappe.throw(_("Invoice {0} already exists (company {1}).").format(data["number"], owner))


def create_invoice(data: dict, file_name: str, xml: str, options):
	"""options: company, item_code, customer_group, territory. Returns the draft."""
	from frappe.contacts.doctype.address.address import get_company_address

	settings = get_settings(options.company)
	if not settings:
		frappe.throw(_("Company {0} is not in the regime forfettario.").format(options.company))
	check(data, settings)

	customer = get_customer(data["buyer"], options.customer_group, options.territory)
	item_uom = frappe.get_cached_value("Item", options.item_code, "stock_uom")
	invoice = frappe.new_doc("Sales Invoice")
	invoice.update(
		dict(
			company=options.company,
			customer=customer,
			customer_address=get_address(customer, data["buyer"]),
			company_address=get_company_address(options.company).company_address,
			currency=data["currency"],
			set_posting_time=1,
			posting_date=data["date"],
			type_of_document=data["type"],
			original_e_invoice=file_name,
			original_e_invoice_total=data["total"],
			# not a real series: deleting the draft must not give its number to a new invoice
			naming_series=data["number"],
			ignore_pricing_rule=1,
			disable_rounded_total=1,
			ignore_default_payment_terms_template=1,
			terms=f"<p>{frappe.utils.escape_html(data['note'])}</p>" if data["note"] else None,
		)
	)
	for fee in data["fees"]:
		rate = fee["total"] / fee["qty"]
		discounted = fee["discount"] and abs(fee["price"] * (1 - fee["discount"] / 100) - rate) < 0.01
		invoice.append(
			"items",
			dict(
				item_code=options.item_code,
				description=frappe.utils.escape_html(fee["description"]).replace("\n", "<br>"),
				qty=fee["qty"],
				uom=get_uom(fee["uom"], item_uom),
				conversion_factor=1,
				price_list_rate=fee["price"] if discounted else rate,
				discount_percentage=fee["discount"] if discounted else 0,
				rate=rate,
			),
		)
	add_tax_rows(invoice, data, settings)

	invoice.set_missing_values()
	set_payment_schedule(invoice, data)
	invoice.insert(set_name=data["number"])
	# insert fills in the default terms of the customer or company again
	keep_xml_due_dates(invoice)
	invoice.save()

	frappe.get_doc(
		dict(
			doctype="File",
			# the prefix keeps core from taking it for an e-invoice of its own (it deletes those on cancel)
			file_name=f"originale_{file_name}",
			attached_to_doctype="Sales Invoice",
			attached_to_name=invoice.name,
			content=xml,
			is_private=1,
		)
	).insert()
	if message := total_mismatch(invoice):
		invoice.add_comment("Comment", message)
	return invoice


def add_tax_rows(invoice, data: dict, settings):
	for amount, account, description in (
		(data["rivalsa"], settings.get("rivalsa_account"), "Rivalsa INPS"),
		(data["bollo"], settings.get("bollo_account"), "Imposta di bollo"),
	):
		if not amount:
			continue
		if not account:
			frappe.throw(_("Set the account for {0} on Company {1}.").format(description, settings.name))
		invoice.append(
			"taxes",
			dict(
				charge_type="Actual",
				account_head=account,
				description=description,
				tax_amount=amount,
				cost_center=settings.cost_center,
			),
		)
	invoice.append(
		"taxes",
		dict(
			charge_type="On Net Total",
			account_head=settings.forfettario_vat_account,
			description=VAT_ROW_DESCRIPTION,
			rate=0,
			tax_exemption_reason=settings.get("forfettario_natura") or c.NATURA_FORFETTARIO,
			tax_exemption_law=settings.get("forfettario_law_reference") or c.FORFETTARIO_LAW_REFERENCE,
		),
	)


def set_payment_schedule(invoice, data: dict):
	invoice.payment_schedule = []
	payments = data["payments"] or [dict(mode="MP05", due_date=data["date"], amount=data["total"])]
	whole = sum(p["amount"] for p in payments)
	for payment in payments:
		# MP05 -> the Mode of Payment with code "MP05-Bonifico"
		mode = frappe.db.get_value("Mode of Payment", {"mode_of_payment_code": ["like", f"{payment['mode']}-%"]})
		due_date = max(getdate(payment["due_date"] or data["date"]), getdate(data["date"]))
		invoice.append(
			"payment_schedule",
			dict(
				mode_of_payment=mode,
				due_date=due_date,
				invoice_portion=flt(payment["amount"] / whole * 100, 6) if whole else 100,
				payment_amount=payment["amount"],
			),
		)
	invoice.due_date = max(row.due_date for row in invoice.payment_schedule)


def total_mismatch(invoice) -> str | None:
	expected = flt(invoice.get("original_e_invoice_total"))
	if not expected or abs(flt(invoice.grand_total) - expected) <= TOLERANCE:
		return None
	return _("The invoice total is {0}, the original e-invoice is {1}.").format(
		fmt_money(invoice.grand_total, currency=invoice.currency),
		fmt_money(expected, currency=invoice.currency),
	)


# ---------- Sales Invoice events ----------


def sales_invoice_before_submit(doc, method=None):
	"""An imported invoice must stay equal to the one the customer and SDI have."""
	if doc.get("original_e_invoice") and (message := total_mismatch(doc)):
		frappe.throw(message, title=_("Imported E-Invoice"))


def discard_new_e_invoice(doc):
	"""Remove the XML core writes on every submit, and give its progressive number back."""
	from erpnext.regional.italy.utils import get_e_invoice_attachments

	for attachment in get_e_invoice_attachments(doc) or []:
		prefix, number = attachment.file_name.removesuffix(".xml").split("_", 1)
		# 5 digits: Frappe adds a hash after them when a file with that name is still on disk
		number = number[:5]
		frappe.delete_doc("File", attachment.name, ignore_permissions=True, force=True)
		series = frappe.qb.DocType("Series")
		(
			frappe.qb.update(series)
			.set(series.current, series.current - 1)
			.where((series.name == f"{prefix}_") & (series.current == frappe.utils.cint(number)))
		).run()

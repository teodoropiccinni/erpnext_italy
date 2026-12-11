"""FatturaPA XML (format 1.2, FPR12 / FPA12) for regime forfettario (RF19) invoices.

Core erpnext.regional.italy writes the e-invoice on submit from its own
template, but that template knows nothing of the forfettario: it reads every
non-Actual tax row as VAT (the 4% rivalsa INPS would become a 4% VAT rate),
has no DatiCassaPrevidenziale and writes "VENDITA" as Causale.

For a company in RF19 this module replaces core's file right after core has
written it (same name, same progressive number):

- lines: AliquotaIVA 0.00 and the Natura of the 0% VAT row (N2.2 by default);
- rivalsa INPS: DatiCassaPrevidenziale (TipoCassa TC22, AlCassa, ImportoContributoCassa,
  ImponibileCassa, AliquotaIVA 0.00, Natura), and in the summary of its Natura;
- stamp duty charged to the customer: a line with Natura N1 (excluded from the VAT
  base, art. 15 DPR 633/72) and DatiBollo; when the duty is due but not charged,
  DatiBollo only;
- DatiRiepilogo per Natura, with the law reference; ImponibileImporto = lines +
  cassa of that Natura, as SDI checks;
- Causale: the forfettario note, in chunks of 200 characters;
- credit notes (TD04): amounts written as positive numbers.

The XML is built with ElementTree, in the element order of the XSD
(Schema_del_file_xml_FatturaPA_v1.2.2.xsd), and text is reduced to the
Latin-1 range the schema allows.
"""

import re
import unicodedata
from xml.etree import ElementTree as ET

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, strip_html_tags

from erpnext_italy import constants as c
from erpnext_italy.forfettario import bollo_due, code, get_settings

NAMESPACE = "http://ivaservizi.agenziaentrate.gov.it/docs/xsd/fatture/v1.2"
ITALY = "IT"
RECIPIENT_FOREIGN = "XXXXXXX"  # customer without an Italian VAT/fiscal code
RECIPIENT_UNKNOWN = "0000000"  # Italian customer without SDI code: PEC or cassetto fiscale
CAP_FOREIGN = "00000"
NATURA_BOLLO = "N1"
BOLLO_LAW_REFERENCE = "Imposta di bollo addebitata al cliente, esclusa art. 15 DPR 633/72"
CAUSALE_LENGTH = 200

ET.register_namespace("p", NAMESPACE)


# ---------- pure helpers (no database) ----------


def amount(value, sign: int = 1) -> str:
	"""Amount2DecimalType: '1234.50'. sign=-1 turns a credit note's negatives positive."""
	return f"{flt(flt(value) * sign, 2):.2f}".replace("-0.00", "0.00")


def decimal8(value, sign: int = 1) -> str:
	"""Amount8DecimalType / QuantitaType: 2 to 8 decimals, trailing zeros dropped."""
	text = f"{flt(value) * sign:.8f}".rstrip("0")
	whole, _sep, decimals = text.partition(".")
	text = f"{whole}.{decimals.ljust(2, '0')}"
	return "0.00" if text in ("-0.00", "0.00") else text


def rate(value) -> str:
	"""RateType: '4.00', '0.00'."""
	return f"{abs(flt(value, 2)):.2f}"


_TYPOGRAPHIC = str.maketrans(
	{
		"‘": "'",
		"’": "'",
		"‚": "'",
		"“": '"',
		"”": '"',
		"„": '"',
		"–": "-",
		"—": "-",
		"−": "-",
		"…": "...",
		"•": "-",
		"→": "->",
		"€": "EUR",
		" ": " ",
	}
)


def latin(text, max_length: int | None = None, *, multiline: bool = False) -> str | None:
	"""Text restricted to Basic Latin + Latin-1 Supplement (the XSD pattern), trimmed.

	Typographic characters get their plain equivalent, accented letters outside
	Latin-1 lose the accent, anything else is dropped. None when nothing is left.
	"""
	text = cstr(text).translate(_TYPOGRAPHIC).replace("\r", "")
	out = []
	for ch in text:
		if ord(ch) > 0xFF:
			ch = "".join(x for x in unicodedata.normalize("NFKD", ch) if ord(x) <= 0xFF and not unicodedata.combining(x))
		out.append(ch)
	text = "".join(out)
	text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", text)
	if multiline:
		text = re.sub(r"[ \t]+", " ", text)
		text = re.sub(r"\n\s*\n+", "\n", text).strip()
	else:
		text = re.sub(r"\s+", " ", text).strip()
	if max_length:
		text = text[:max_length].rstrip()
	return text or None


def chunks(text, size: int = CAUSALE_LENGTH) -> list[str]:
	"""Split text in pieces of at most `size` characters, at spaces when possible."""
	text = latin(text) or ""
	out = []
	while text:
		if len(text) <= size:
			out.append(text)
			break
		cut = text.rfind(" ", 0, size + 1)
		cut = cut if cut > 0 else size
		out.append(text[:cut].rstrip())
		text = text[cut:].lstrip()
	return out


def strip_country(tax_id, country: str) -> str:
	"""'IT01234567890' -> '01234567890' (IdCodice has no country prefix)."""
	tax_id = re.sub(r"[\s.\-]", "", cstr(tax_id)).upper()
	if country and tax_id.startswith(country.upper()):
		tax_id = tax_id[len(country) :]
	return tax_id


def summarize(lines: list[dict], cassa: list[dict], laws: dict[str, str]) -> list[dict]:
	"""DatiRiepilogo: one row per (rate, Natura), taxable = lines + cassa of that key.

	Amounts are already signed for the document (credit notes positive).
	"""
	rows: dict[tuple, dict] = {}

	def add(vat_rate, natura, taxable):
		key = (rate(vat_rate), natura or "")
		row = rows.setdefault(
			key,
			dict(vat_rate=key[0], natura=natura or None, taxable=0.0, tax=0.0, law=laws.get(natura or "")),
		)
		row["taxable"] = flt(row["taxable"] + flt(taxable), 2)

	for line in lines:
		add(line["vat_rate"], line.get("natura"), line["total"])
	for row in cassa:
		add(row["vat_rate"], row.get("natura"), row["amount"])
	return list(rows.values())


# ---------- XML ----------


def _sub(parent, tag, text=None, *, required=False):
	"""Append <tag>; skip optional elements without text."""
	if text is None or text == "":
		if required:
			frappe.throw(_("E-invoice: {0} is missing.").format(tag), title=_("E-Invoicing Information Missing"))
		return None
	el = ET.SubElement(parent, tag)
	el.text = cstr(text)
	return el


def _address(parent, tag, addr):
	el = ET.SubElement(parent, tag)
	_sub(el, "Indirizzo", addr["street"], required=True)
	_sub(el, "NumeroCivico", addr.get("number"))
	_sub(el, "CAP", addr["cap"], required=True)
	_sub(el, "Comune", addr["city"], required=True)
	_sub(el, "Provincia", addr.get("province"))
	_sub(el, "Nazione", addr["country"], required=True)


def _id_fiscale(parent, tag, country, code_):
	el = ET.SubElement(parent, tag)
	_sub(el, "IdPaese", country, required=True)
	_sub(el, "IdCodice", code_, required=True)


def _anagrafica(parent, party):
	el = ET.SubElement(parent, "Anagrafica")
	if party.get("name"):
		_sub(el, "Denominazione", party["name"])
	else:
		_sub(el, "Nome", party.get("first_name"), required=True)
		_sub(el, "Cognome", party.get("last_name"), required=True)


def render(data: dict) -> bytes:
	"""FatturaPA XML from the data collected by `collect` (pure, testable)."""
	root = ET.Element(f"{{{NAMESPACE}}}FatturaElettronica", versione=data["format"])

	# --- header
	header = ET.SubElement(root, "FatturaElettronicaHeader")
	tx = ET.SubElement(header, "DatiTrasmissione")
	_id_fiscale(tx, "IdTrasmittente", data["transmitter"]["country"], data["transmitter"]["code"])
	_sub(tx, "ProgressivoInvio", data["progressive"], required=True)
	_sub(tx, "FormatoTrasmissione", data["format"])
	_sub(tx, "CodiceDestinatario", data["recipient_code"], required=True)
	_sub(tx, "PECDestinatario", data.get("recipient_pec"))

	seller = data["seller"]
	ced = ET.SubElement(header, "CedentePrestatore")
	ana = ET.SubElement(ced, "DatiAnagrafici")
	_id_fiscale(ana, "IdFiscaleIVA", seller["vat_country"], seller["vat_code"])
	_sub(ana, "CodiceFiscale", seller.get("fiscal_code"))
	_anagrafica(ana, seller)
	_sub(ana, "RegimeFiscale", seller["regime"], required=True)
	_address(ced, "Sede", seller["address"])
	if seller.get("rea"):
		rea = ET.SubElement(ced, "IscrizioneREA")
		_sub(rea, "Ufficio", seller["rea"]["office"], required=True)
		_sub(rea, "NumeroREA", seller["rea"]["number"], required=True)
		_sub(rea, "CapitaleSociale", seller["rea"].get("capital"))
		_sub(rea, "SocioUnico", seller["rea"].get("sole_member"))
		_sub(rea, "StatoLiquidazione", seller["rea"]["liquidation"])

	buyer = data["buyer"]
	ces = ET.SubElement(header, "CessionarioCommittente")
	ana = ET.SubElement(ces, "DatiAnagrafici")
	if buyer.get("vat_code"):
		_id_fiscale(ana, "IdFiscaleIVA", buyer["vat_country"], buyer["vat_code"])
	_sub(ana, "CodiceFiscale", buyer.get("fiscal_code"))
	if not (buyer.get("vat_code") or buyer.get("fiscal_code")):
		frappe.throw(
			_("E-invoice: the customer needs a Tax ID or a Fiscal Code."),
			title=_("E-Invoicing Information Missing"),
		)
	_anagrafica(ana, buyer)
	_address(ces, "Sede", buyer["address"])

	# --- body
	body = ET.SubElement(root, "FatturaElettronicaBody")
	gen = ET.SubElement(body, "DatiGenerali")
	doc = data["document"]
	dgd = ET.SubElement(gen, "DatiGeneraliDocumento")
	_sub(dgd, "TipoDocumento", doc["type"], required=True)
	_sub(dgd, "Divisa", doc["currency"], required=True)
	_sub(dgd, "Data", doc["date"], required=True)
	_sub(dgd, "Numero", doc["number"], required=True)
	if doc.get("bollo"):
		bollo = ET.SubElement(dgd, "DatiBollo")
		_sub(bollo, "BolloVirtuale", "SI")
		_sub(bollo, "ImportoBollo", amount(doc["bollo"]))
	for row in doc.get("cassa") or []:
		cassa = ET.SubElement(dgd, "DatiCassaPrevidenziale")
		_sub(cassa, "TipoCassa", row["type"], required=True)
		_sub(cassa, "AlCassa", rate(row["rate"]))
		_sub(cassa, "ImportoContributoCassa", amount(row["amount"]))
		_sub(cassa, "ImponibileCassa", amount(row["base"]) if row.get("base") is not None else None)
		_sub(cassa, "AliquotaIVA", rate(row["vat_rate"]))
		_sub(cassa, "Natura", row.get("natura"))
	_sub(dgd, "ImportoTotaleDocumento", amount(doc["total"]))
	if flt(doc.get("rounding")):
		_sub(dgd, "Arrotondamento", amount(doc["rounding"]))
	for text in doc.get("causale") or []:
		_sub(dgd, "Causale", text)

	for ref in data.get("orders") or []:
		el = ET.SubElement(gen, "DatiOrdineAcquisto")
		_sub(el, "IdDocumento", ref["id"], required=True)
		_sub(el, "Data", ref.get("date"))
	for ref in data.get("linked") or []:
		el = ET.SubElement(gen, "DatiFattureCollegate")
		_sub(el, "IdDocumento", ref["id"], required=True)
		_sub(el, "Data", ref.get("date"))

	goods = ET.SubElement(body, "DatiBeniServizi")
	for line in data["lines"]:
		el = ET.SubElement(goods, "DettaglioLinee")
		_sub(el, "NumeroLinea", line["no"])
		if line.get("item_code"):
			art = ET.SubElement(el, "CodiceArticolo")
			_sub(art, "CodiceTipo", "INTERNO")
			_sub(art, "CodiceValore", line["item_code"])
		_sub(el, "Descrizione", line["description"], required=True)
		_sub(el, "Quantita", decimal8(line["qty"]))
		_sub(el, "UnitaMisura", line.get("uom"))
		_sub(el, "PrezzoUnitario", decimal8(line["unit_price"]))
		_sub(el, "PrezzoTotale", decimal8(line["total"]))
		_sub(el, "AliquotaIVA", rate(line["vat_rate"]))
		_sub(el, "Natura", line.get("natura"))
	for row in data["summary"]:
		el = ET.SubElement(goods, "DatiRiepilogo")
		_sub(el, "AliquotaIVA", row["vat_rate"])
		_sub(el, "Natura", row.get("natura"))
		_sub(el, "ImponibileImporto", amount(row["taxable"]))
		_sub(el, "Imposta", amount(row["tax"]))
		_sub(el, "RiferimentoNormativo", latin(row.get("law"), 100))

	payment = data.get("payment")
	if payment and payment.get("details"):
		pay = ET.SubElement(body, "DatiPagamento")
		_sub(pay, "CondizioniPagamento", payment["terms"])
		for row in payment["details"]:
			el = ET.SubElement(pay, "DettaglioPagamento")
			_sub(el, "ModalitaPagamento", row["mode"], required=True)
			_sub(el, "DataScadenzaPagamento", row.get("due_date"))
			_sub(el, "ImportoPagamento", amount(row["amount"]))
			_sub(el, "IstitutoFinanziario", row.get("bank"))
			_sub(el, "IBAN", row.get("iban"))
			_sub(el, "ABI", row.get("abi"))
			_sub(el, "CAB", row.get("cab"))
			_sub(el, "BIC", row.get("bic"))

	ET.indent(root, space="  ")
	return ET.tostring(root, encoding="UTF-8", xml_declaration=True)


# ---------- data from the documents ----------


def _address_data(name: str, *, foreign_cap: bool = True) -> dict:
	addr = frappe.get_cached_doc("Address", name)
	country = cstr(addr.country_code).upper()
	if not country:
		frappe.throw(_("Set the Country Code on Address {0}.").format(name), title=_("E-Invoicing Information Missing"))
	cap = re.sub(r"\s", "", cstr(addr.pincode))
	if country == ITALY:
		if not re.fullmatch(r"\d{5}", cap):
			frappe.throw(
				_("Address {0}: the postal code (CAP) must have 5 digits.").format(name),
				title=_("E-Invoicing Information Missing"),
			)
	elif foreign_cap:
		cap = CAP_FOREIGN
	street = ", ".join(x for x in (addr.address_line1, addr.address_line2) if x)
	return dict(
		street=latin(street, 60),
		cap=cap,
		city=latin(addr.city, 60),
		province=(cstr(addr.get("state_code")).upper()[:2] or None) if country == ITALY else None,
		country=country,
	)


def collect(doc, progressive_number: str) -> dict:
	"""Everything the XML needs, read from the Sales Invoice and its masters."""
	settings = get_settings(doc.company)
	if not settings:
		frappe.throw(_("Company {0} is not in the regime forfettario (RF19).").format(doc.company))
	if not doc.get("company_address"):
		frappe.throw(_("Set an Address on Company {0}.").format(doc.company), title=_("E-Invoicing Information Missing"))
	if not doc.get("customer_address"):
		frappe.throw(_("Set the Customer Address."), title=_("E-Invoicing Information Missing"))

	from erpnext.regional.italy.utils import get_unamended_name

	sign = -1 if doc.get("is_return") else 1
	company = settings
	seller_address = _address_data(doc.company_address, foreign_cap=False)
	seller_country = seller_address["country"]
	if not company.get("tax_id") or not company.get("fiscal_code"):
		frappe.throw(
			_("Set both the Tax ID and the Fiscal Code on Company {0}.").format(company.name),
			title=_("E-Invoicing Information Missing"),
		)

	# --- customer
	customer = frappe.get_cached_doc("Customer", doc.customer)
	buyer_address = _address_data(doc.customer_address)
	buyer_country = buyer_address["country"]
	is_pa = cint(customer.get("is_public_administration"))
	vat_code = strip_country(customer.get("tax_id") or doc.get("tax_id"), buyer_country)
	fiscal_code = cstr(customer.get("fiscal_code")).strip().upper() or None
	buyer = dict(
		vat_country=buyer_country,
		vat_code=vat_code or None,
		fiscal_code=fiscal_code if buyer_country == ITALY else None,
		address=buyer_address,
	)
	if customer.customer_type == "Individual" and not vat_code:
		buyer.update(
			first_name=latin(customer.get("italy_customer_first_name"), 60),
			last_name=latin(customer.get("italy_customer_last_name"), 60),
		)
		if not (buyer["first_name"] and buyer["last_name"]):
			frappe.throw(
				_("Set the First Name and Last Name of the private customer {0}.").format(doc.customer),
				title=_("E-Invoicing Information Missing"),
			)
	else:
		buyer["name"] = latin(doc.customer_name or customer.customer_name, 80)
	if buyer_country != ITALY and not vat_code:
		frappe.throw(
			_("Set the Tax ID of the foreign customer {0}.").format(doc.customer),
			title=_("E-Invoicing Information Missing"),
		)

	recipient = cstr(customer.get("recipient_code")).strip().upper()
	pec = cstr(customer.get("pec")).strip() or None
	if buyer_country != ITALY:
		recipient, pec = RECIPIENT_FOREIGN, None
	elif is_pa and len(recipient) != 6:
		frappe.throw(
			_("Set the 6-character Recipient Code (Codice Univoco Ufficio) of the public administration {0}.").format(
				doc.customer
			),
			title=_("E-Invoicing Information Missing"),
		)
	elif not recipient:
		recipient = RECIPIENT_UNKNOWN
	if recipient != RECIPIENT_UNKNOWN:
		pec = None

	# --- tax rows
	vat_account = settings.get("forfettario_vat_account")
	natura = code(settings.get("forfettario_natura") or c.NATURA_FORFETTARIO)
	law = settings.get("forfettario_law_reference") or c.FORFETTARIO_LAW_REFERENCE
	cassa, extra_lines, bollo_charged = [], [], 0.0
	for row in doc.get("taxes") or []:
		if row.account_head == vat_account and row.charge_type != "Actual":
			if flt(row.tax_amount):
				frappe.throw(_("Row {0}: an RF19 invoice cannot carry VAT.").format(row.idx))
			natura = code(row.tax_exemption_reason) or natura
			law = row.tax_exemption_law or law
		elif row.account_head == settings.get("bollo_account") and row.charge_type == "Actual":
			bollo_charged += flt(row.tax_amount) * sign
		elif (
			settings.get("rivalsa_enabled")
			and row.account_head == settings.get("rivalsa_account")
			and row.charge_type != "Actual"
		):
			cassa.append(
				dict(
					type=code(settings.get("rivalsa_cassa_type") or c.CASSA_INPS),
					rate=row.rate,
					amount=flt(row.tax_amount) * sign,
					base=flt(doc.net_total) * sign,
					vat_rate=0,
				)
			)
		elif flt(row.tax_amount):
			extra_lines.append(row)

	for row in cassa:
		row["natura"] = natura

	# --- lines
	lines = []
	for item in doc.items:
		qty = abs(flt(item.qty)) or 1.0
		total = flt(item.net_amount) * sign
		description = latin(strip_html_tags(item.description or ""), 1000, multiline=True)
		lines.append(
			dict(
				no=len(lines) + 1,
				item_code=latin(item.item_code, 35),
				description=description or latin(item.item_name, 1000),
				qty=qty,
				uom=latin(item.get("uom") or item.get("stock_uom"), 10),
				unit_price=total / qty,
				total=total,
				vat_rate=0,
				natura=natura,
			)
		)
	for row in extra_lines:  # other charges (e.g. expenses re-invoiced) are part of the fee
		total = flt(row.tax_amount) * sign
		lines.append(
			dict(
				no=len(lines) + 1,
				description=latin(row.description or row.account_head, 1000),
				qty=1,
				unit_price=total,
				total=total,
				vat_rate=0,
				natura=natura,
			)
		)

	bollo_amount = None
	if bollo_charged:
		bollo_amount = abs(bollo_charged)
		lines.append(
			dict(
				no=len(lines) + 1,
				description="Imposta di bollo",
				qty=1,
				unit_price=bollo_charged,
				total=bollo_charged,
				vat_rate=0,
				natura=NATURA_BOLLO,
			)
		)
	elif bollo_due(abs(flt(doc.grand_total)), settings.get("bollo_threshold") or c.BOLLO_THRESHOLD):
		# due but paid by the seller: declared, not on the lines
		bollo_amount = flt(settings.get("bollo_amount")) or c.BOLLO_AMOUNT

	summary = summarize(lines, cassa, {natura: law, NATURA_BOLLO: BOLLO_LAW_REFERENCE})

	grand_total = flt(doc.grand_total) * sign
	summed = flt(sum(r["taxable"] + r["tax"] for r in summary), 2)
	if abs(summed - grand_total) > 0.01:
		frappe.throw(
			_(
				"E-invoice: lines, cassa and stamp duty add up to {0}, the invoice total is {1}. "
				"Check discounts or charges the e-invoice cannot show."
			).format(summed, grand_total)
		)

	total, rounding = grand_total, 0.0
	if not cint(doc.get("disable_rounded_total")) and flt(doc.get("rounded_total")):
		total = flt(doc.rounded_total) * sign
		rounding = flt(total - grand_total, 2)

	# --- document
	number = get_unamended_name(doc)
	if len(number) > 20:
		frappe.throw(_("E-invoice: the invoice number {0} is longer than 20 characters.").format(number))
	doc_type = code(doc.get("type_of_document")) or ("TD04" if doc.get("is_return") else "TD01")

	linked = []
	if doc.get("is_return") and doc.get("return_against"):
		original = frappe.get_doc("Sales Invoice", doc.return_against)
		linked.append(dict(id=get_unamended_name(original), date=cstr(getdate(original.posting_date))))
	orders = []
	if doc.get("po_no"):
		orders.append(dict(id=latin(doc.po_no, 20), date=cstr(getdate(doc.po_date)) if doc.get("po_date") else None))

	rea = None
	if company.get("registration_number") and company.get("registrar_office_province"):
		rea = dict(
			office=cstr(company.registrar_office_province).upper()[:2],
			number=latin(company.registration_number, 20),
			capital=amount(company.share_capital_amount) if flt(company.get("share_capital_amount")) else None,
			sole_member=code(company.get("no_of_members")) or None,
			liquidation=code(company.get("liquidation_state")) or "LN",
		)

	return dict(
		format="FPA12" if is_pa else "FPR12",
		progressive=cstr(progressive_number),
		recipient_code=recipient,
		recipient_pec=pec,
		transmitter=dict(country=seller_country, code=cstr(company.fiscal_code).strip().upper()),
		seller=dict(
			vat_country=seller_country,
			vat_code=strip_country(company.tax_id, seller_country),
			fiscal_code=cstr(company.fiscal_code).strip().upper(),
			name=latin(company.company_name, 80),
			regime=c.FORFETTARIO_REGIME,
			address=seller_address,
			rea=rea,
		),
		buyer=buyer,
		document=dict(
			type=doc_type,
			currency=doc.currency,
			date=cstr(getdate(doc.posting_date)),
			number=number,
			bollo=bollo_amount,
			cassa=cassa,
			total=total,
			rounding=rounding,
			causale=chunks(settings.get("forfettario_invoice_note") or c.FORFETTARIO_INVOICE_NOTE),
		),
		orders=orders,
		linked=linked,
		lines=lines,
		summary=summary,
		payment=None if doc.get("is_return") else _payment(doc, sign),
	)


def _payment(doc, sign: int) -> dict | None:
	details = []
	for row in doc.get("payment_schedule") or []:
		mode = row.get("mode_of_payment_code") or (
			row.get("mode_of_payment")
			and frappe.get_cached_value("Mode of Payment", row.mode_of_payment, "mode_of_payment_code")
		)
		if not mode:
			return None  # core already asks for it on submit
		iban = re.sub(r"\s", "", cstr(row.get("bank_account_iban"))).upper() or None
		details.append(
			dict(
				mode=code(mode),
				due_date=cstr(getdate(row.due_date)) if row.get("due_date") else None,
				amount=flt(row.payment_amount) * sign,
				bank=latin(row.get("bank_account_name"), 80),
				iban=iban,
				abi=iban[5:10] if iban and iban.startswith(ITALY) else None,
				cab=iban[10:15] if iban and iban.startswith(ITALY) else None,
				bic=cstr(row.get("bank_account_swift_number")).strip().upper() or None,
			)
		)
	if not details:
		return None
	return dict(terms="TP01" if len(details) > 1 else "TP02", details=details)


# ---------- attachment ----------


def attach(doc):
	"""Write the RF19 XML into core's file, keeping its name and progressive number.

	The file is overwritten in place: deleting core's File and saving a new one
	with the same name does not work, because Frappe removes the old file from
	disk only after commit, so the new one would get a hash suffix
	(IT…_00002107cd4.xml) that SDI rejects.
	"""
	from frappe.core.doctype.file.utils import get_content_hash

	from erpnext.regional.italy.utils import get_e_invoice_attachments, get_progressive_name_and_number

	if not doc.get("company_tax_id"):
		doc.company_tax_id = frappe.get_cached_value("Company", doc.company, "tax_id")

	existing = get_e_invoice_attachments(doc) or []
	if existing:
		file = frappe.get_doc("File", existing[0].name)
		progressive_number = file.file_name.removesuffix(".xml").split("_", 1)[1]
		content = render(collect(doc, progressive_number))
		with open(file.get_full_path(), "wb") as f:
			f.write(content)
		file.db_set(dict(file_size=len(content), content_hash=get_content_hash(content)))
		return file

	progressive_name, progressive_number = get_progressive_name_and_number(doc)
	content = render(collect(doc, progressive_number))
	file = frappe.get_doc(
		dict(
			doctype="File",
			file_name=progressive_name + ".xml",
			attached_to_doctype=doc.doctype,
			attached_to_name=doc.name,
			is_private=1,
			content=content,
		)
	)
	file.save()
	return file


def sales_invoice_on_submit(doc, method=None):
	"""Runs after core's on_submit (erpnext is installed first) and replaces its XML."""
	if doc.get("is_opening") == "Yes" or not get_settings(doc.company):
		return
	attach(doc)


@frappe.whitelist()
def generate_single_invoice(docname: str):
	"""Override of core's "Generate E-Invoice" for RF19 companies."""
	doc = frappe.get_doc("Sales Invoice", docname)
	frappe.has_permission("Sales Invoice", doc=doc, throw=True)
	if not get_settings(doc.company):
		from erpnext.regional.italy.utils import generate_single_invoice as core_generate

		return core_generate(docname)
	return attach(doc).file_url

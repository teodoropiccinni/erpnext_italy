"""Import Supplier Invoice (core doctype): what core leaves out for Italian companies.

- a single .xml or .xml.p7m file can be attached instead of a zip;
- signed .xml.p7m files are opened and their XML imported;
- DatiCassaPrevidenziale (cassa / rivalsa INPS) becomes an item line: core drops it, so
  the invoice total is too low;
- regime forfettario: VAT is not deductible, so the VAT rows are posted to the expense
  account of the items. "Valuation and Total" is not enough: without a stock item ERPNext
  still posts the tax to its own account;
- the VAT row shows its rate: core writes a fixed amount, whose rate is always 0;
- lines worth 0 (notes) are added to the description of the line before: as items ERPNext
  refuses quantity 0 and replaces a rate of 0 with the item's price;
- the due dates of the XML replace the default payment terms template;
- the supplier's address gets its province;
- a comment warns when the invoice does not match the total in the XML.
"""

import re
import zipfile

import frappe
from bs4 import BeautifulSoup
from erpnext.regional.doctype.import_supplier_invoice.import_supplier_invoice import ImportSupplierInvoice
from frappe import _
from frappe.utils import cstr, flt, fmt_money

from erpnext_italy.einvoice import is_italian
from erpnext_italy.forfettario import is_forfettario
from erpnext_italy.utils.p7m import extract_xml_from_p7m

TOLERANCE = 0.01


def decode_xml(content: bytes) -> str:
	"""Text of an XML file: byte order mark, then the declared encoding, then UTF-8."""
	if content.startswith((b"\xff\xfe", b"\xfe\xff")):
		return content.decode("utf-16")
	declared = re.match(rb"""\s*<\?xml[^>]*encoding=["']([A-Za-z0-9._-]+)["']""", content)
	for encoding in ("utf-8-sig", declared and declared.group(1).decode("ascii"), "cp1252"):
		try:
			if encoding:
				return content.decode(encoding)
		except (UnicodeDecodeError, LookupError):
			continue
	return content.decode("latin-1")


def _text(node, tag) -> str:
	child = node.find(tag)
	return child.text.strip() if child else ""


def cassa_lines(file_content) -> list[dict]:
	"""One entry per DatiCassaPrevidenziale: description, amount, VAT rate."""
	lines = []
	for row in file_content.find_all("DatiCassaPrevidenziale"):
		rate = flt(_text(row, "AlCassa"))
		lines.append(
			dict(
				description=f"Contributo cassa previdenziale {_text(row, 'TipoCassa')} {rate:g}%",
				amount=flt(_text(row, "ImportoContributoCassa")),
				vat_rate=flt(_text(row, "AliquotaIVA")),
			)
		)
	return lines


def fix_zero_quantity(item: dict, line_total: float, is_return: bool = False):
	"""ERPNext refuses quantity 0: one unit at the line's total."""
	if flt(item["qty"]):
		return
	item["qty"] = -1 if is_return or line_total < 0 else 1
	item["rate"] = abs(line_total)


def merge_zero_lines(items: list[dict]) -> list[dict]:
	"""Lines worth 0 (notes, order references) become text of the line before them.

	As items they would not stay at 0: ERPNext fills an empty rate with the item's price.
	"""
	valued = [item for item in items if flt(item["qty"]) * flt(item["rate"])]
	if not valued:
		return items
	merged, notes = [], []
	for item in items:
		if flt(item["qty"]) * flt(item["rate"]):
			merged.append(item)
		target = merged[-1] if merged else None
		if target is not item:
			notes.append(item["description"])
		if target:
			for note in notes:
				if note not in target["description"]:
					target["description"] += f"\n{note}"
			notes = []
	return merged


def document_total(file_content) -> float | None:
	"""ImportoTotaleDocumento (optional in the XML), else taxable + VAT of the summary."""
	if total := _text(file_content, "ImportoTotaleDocumento"):
		return abs(flt(total))
	summary = file_content.find_all("DatiRiepilogo")
	if not summary:
		return None
	return abs(flt(sum(flt(_text(r, "ImponibileImporto")) + flt(_text(r, "Imposta")) for r in summary), 2))


def vat_rates(file_content) -> list[float]:
	"""Rate of each VAT row, in the order core writes them."""
	return [flt(_text(r, "AliquotaIVA")) for r in file_content.find_all("DatiRiepilogo") if r.find("AliquotaIVA")]


def set_vat_rate(invoice, rates: list[float]):
	"""With one rate for the whole invoice, calculate the VAT from it.

	The amount in the XML wins: with several rates, or when ERPNext would calculate a
	different VAT (rounding, base not equal to the lines), the fixed amount stays.
	"""
	if len(rates) != 1 or len(invoice.taxes) != 1 or not rates[0]:
		return
	row = invoice.taxes[0]
	amount = flt(row.tax_amount, 2)
	row.charge_type, row.rate = "On Net Total", rates[0]
	invoice.calculate_taxes_and_totals()
	if flt(row.tax_amount, 2) != amount:
		row.charge_type, row.rate, row.tax_amount = "Actual", 0, amount
		invoice.calculate_taxes_and_totals()


def vat_cost_account(items) -> tuple[str | None, str | None]:
	"""Expense account and cost center of the largest line."""
	items = [row for row in items if row.get("expense_account")]
	if not items:
		return None, None
	largest = max(items, key=lambda row: abs(flt(row.get("amount"))))
	return largest.get("expense_account"), largest.get("cost_center")


def read_files(path: str, file_name: str):
	"""(name, function returning the bytes) for each file of a zip, or for a single file."""
	if not zipfile.is_zipfile(path):
		with open(path, "rb") as f:
			content = f.read()
		yield file_name, lambda: content
		return
	with zipfile.ZipFile(path) as zf:
		for name in zf.namelist():
			if not name.endswith("/") and not name.startswith("__MACOSX/"):
				yield name, lambda name=name: zf.read(name)


class ItalianImportSupplierInvoice(ImportSupplierInvoice):
	@frappe.whitelist(methods=["POST"])
	def process_file_data(self):
		if not self.zip_file:
			frappe.throw(_("Attach the e-invoice file (.xml, .xml.p7m or a .zip of them) and save first."))
		return super().process_file_data()

	def import_zip_file(self):
		if not is_italian(self.company):
			return super().import_zip_file()

		zip_file = frappe.get_doc(
			"File",
			{"file_url": self.zip_file, "attached_to_doctype": self.doctype, "attached_to_name": self.name},
		)
		for file_name, read in read_files(zip_file.get_full_path(), zip_file.file_name):
			signed = file_name.lower().endswith(".p7m")
			try:
				content = read()
				if signed:
					content = extract_xml_from_p7m(content)
				text = decode_xml(content)
			except Exception:
				self.log_unreadable_file(file_name)
				continue

			# the readable XML is attached, so a signed file loses its .p7m ending
			xml_name = file_name[: -len(".p7m")] if signed else file_name
			self.prepare_data_for_import(BeautifulSoup(text, "xml"), xml_name, text)

		if not self.file_count:
			self.log_unreadable_file(zip_file.file_name)

	def append_item(self, line, invoices_args):
		super().append_item(line, invoices_args)
		if is_italian(self.company):
			fix_zero_quantity(invoices_args["items"][-1], flt(_text(line, "PrezzoTotale")), invoices_args["is_return"])

	def prepare_items_for_invoice(self, file_content, invoices_args):
		super().prepare_items_for_invoice(file_content, invoices_args)
		if not is_italian(self.company):
			return
		invoices_args["items"] = merge_zero_lines(invoices_args["items"])
		for line in cassa_lines(file_content):
			negative = invoices_args["is_return"] or line["amount"] < 0
			invoices_args["items"].append(
				dict(
					item_code=self.item_code,
					item_name=line["description"],
					description=line["description"],
					qty=-1 if negative else 1,
					uom=self.default_uom,
					rate=abs(line["amount"]),
					conversion_factor=1.0,
					tax_rate=line["vat_rate"],
				)
			)

	def create_invoice_from_file(self, line, file_content, file_name):
		name = super().create_invoice_from_file(line, file_content, file_name)
		if is_italian(self.company):
			invoice = frappe.get_doc("Purchase Invoice", name)
			keep_xml_due_dates(invoice)
			rates = vat_rates(file_content)
			self.post_vat_to_cost(invoice, rates)
			set_vat_rate(invoice, rates)
			invoice.save()
			set_supplier_province(invoice.supplier, file_content)
			self.check_total(invoice, file_content)
		return name

	def post_vat_to_cost(self, invoice, rates):
		if not is_forfettario(frappe.get_cached_value("Company", self.company, "fiscal_regime")):
			return
		account, cost_center = vat_cost_account(invoice.items)
		if not account or not invoice.taxes:
			return
		for index, row in enumerate(invoice.taxes):
			row.account_head = account
			row.cost_center = cost_center
			row.description = _("Non-deductible VAT")
			if len(rates) == len(invoice.taxes):
				row.description += f" {rates[index]:g}%"

	def check_total(self, invoice, file_content):
		expected = document_total(file_content)
		if expected is None or abs(abs(flt(invoice.grand_total)) - expected) <= TOLERANCE:
			return
		message = _("Check before submitting: the invoice total is {0}, the XML total is {1}.").format(
			fmt_money(abs(invoice.grand_total), currency=invoice.currency),
			fmt_money(expected, currency=invoice.currency),
		)
		invoice.add_comment("Comment", message)
		self.add_comment("Comment", f"{invoice.name} ({frappe.utils.escape_html(cstr(invoice.bill_no))}): {message}")


def keep_xml_due_dates(invoice):
	"""The payment schedule comes from the XML, not from the default terms template.

	With a template that allocates payments by term, ERPNext refuses every payment of the
	invoice, because the rows of the XML have no payment term.
	"""
	if invoice.get("payment_schedule"):
		invoice.payment_terms_template = None
		invoice.ignore_default_payment_terms_template = 1


def set_supplier_province(supplier: str, file_content):
	"""Core writes the province to a field Address does not have."""
	seller = file_content.find("CedentePrestatore")
	office = seller and seller.find("Sede")
	province = office and _text(office, "Provincia").upper()
	if not province:
		return
	for name in frappe.get_all(
		"Address",
		filters=[
			["Dynamic Link", "link_doctype", "=", "Supplier"],
			["Dynamic Link", "link_name", "=", supplier],
			["address_line1", "=", _text(office, "Indirizzo")],
			["pincode", "=", _text(office, "CAP")],
		],
		pluck="name",
	):
		address = frappe.get_doc("Address", name)
		if address.get("state_code"):
			continue
		address.state = address.state or province
		address.state_code = province
		address.save(ignore_permissions=True)

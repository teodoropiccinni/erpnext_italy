"""Import Supplier Invoice (core doctype): what core leaves out for Italian companies.

- signed .xml.p7m files are opened and their XML imported;
- DatiCassaPrevidenziale (cassa / rivalsa INPS) becomes an item line: core drops it, so
  the invoice total is too low;
- regime forfettario: VAT is not deductible, so the VAT rows are posted to the expense
  account of the items. "Valuation and Total" is not enough: without a stock item ERPNext
  still posts the tax to its own account;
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


def document_total(file_content) -> float | None:
	"""ImportoTotaleDocumento (optional in the XML), else taxable + VAT of the summary."""
	if total := _text(file_content, "ImportoTotaleDocumento"):
		return abs(flt(total))
	summary = file_content.find_all("DatiRiepilogo")
	if not summary:
		return None
	return abs(flt(sum(flt(_text(r, "ImponibileImporto")) + flt(_text(r, "Imposta")) for r in summary), 2))


def vat_cost_account(items) -> tuple[str | None, str | None]:
	"""Expense account and cost center of the largest line."""
	items = [row for row in items if row.get("expense_account")]
	if not items:
		return None, None
	largest = max(items, key=lambda row: abs(flt(row.get("amount"))))
	return largest.get("expense_account"), largest.get("cost_center")


class ItalianImportSupplierInvoice(ImportSupplierInvoice):
	def import_zip_file(self):
		if not is_italian(self.company):
			return super().import_zip_file()

		zip_file = frappe.get_doc(
			"File",
			{"file_url": self.zip_file, "attached_to_doctype": self.doctype, "attached_to_name": self.name},
		)
		with zipfile.ZipFile(zip_file.get_full_path()) as zf:
			for file_name in zf.namelist():
				if file_name.endswith("/") or file_name.startswith("__MACOSX/"):
					continue
				signed = file_name.lower().endswith(".p7m")
				try:
					content = zf.read(file_name)
					if signed:
						content = extract_xml_from_p7m(content)
					text = decode_xml(content)
				except Exception:
					self.log_unreadable_file(file_name)
					continue

				# the readable XML is attached, so a signed file loses its .p7m ending
				xml_name = file_name[: -len(".p7m")] if signed else file_name
				self.prepare_data_for_import(BeautifulSoup(text, "xml"), xml_name, text)

	def prepare_items_for_invoice(self, file_content, invoices_args):
		super().prepare_items_for_invoice(file_content, invoices_args)
		if not is_italian(self.company):
			return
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
			self.post_vat_to_cost(invoice)
			set_supplier_province(invoice.supplier, file_content)
			self.check_total(invoice, file_content)
		return name

	def post_vat_to_cost(self, invoice):
		if not is_forfettario(frappe.get_cached_value("Company", self.company, "fiscal_regime")):
			return
		account, cost_center = vat_cost_account(invoice.items)
		if not account or not invoice.taxes:
			return
		for row in invoice.taxes:
			row.account_head = account
			row.cost_center = cost_center
			row.description = _("Non-deductible VAT")
		invoice.save()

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

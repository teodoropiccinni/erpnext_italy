import zipfile

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html, get_link_to_form

from erpnext_italy.sales_import import create_invoice, parse_invoices, total_mismatch
from erpnext_italy.supplier_import import decode_xml, read_files
from erpnext_italy.utils.p7m import extract_xml_from_p7m


class ImportSalesInvoice(Document):
	@frappe.whitelist(methods=["POST"])
	def import_invoices(self):
		self.check_permission("write")
		frappe.has_permission("Sales Invoice", "create", throw=True)

		files = frappe.get_all(
			"File",
			filters={"attached_to_doctype": self.doctype, "attached_to_name": self.name},
			fields=["name", "file_url"],
			order_by="file_name",
		)
		if not files:
			frappe.throw(_("Attach the e-invoice files (.xml, .xml.p7m or .zip) and save first."))

		rows, done, seen = [], 0, set()
		for row in files:
			if row.file_url in seen:
				continue
			seen.add(row.file_url)
			file = frappe.get_doc("File", row.name)
			try:
				contents = [(name, read()) for name, read in read_files(file.get_full_path(), file.file_name)]
			except (OSError, zipfile.BadZipFile) as e:
				rows.append((file.file_name, None, cstr_error(e)))
				continue
			for name, content in contents:
				for invoice, message in self.import_file(name, content):
					rows.append((name, invoice, message))
					done += bool(invoice)

		self.results = "".join(result_row(*row) for row in rows)
		self.status = _("{0} of {1} imported").format(done, len(rows))
		self.save()
		return self.status

	def import_file(self, file_name: str, content: bytes):
		"""[(invoice or None, message)]"""
		try:
			if file_name.lower().endswith(".p7m"):
				content = extract_xml_from_p7m(content)
				file_name = file_name[: -len(".p7m")]
			xml = decode_xml(content)
			invoices = parse_invoices(xml)
		except Exception as e:
			frappe.clear_messages()
			return [(None, cstr_error(e))]
		if not invoices:
			return [(None, _("Not an e-invoice."))]

		results = []
		for data in invoices:
			frappe.db.savepoint("import_sales_invoice")
			try:
				invoice = create_invoice(data, file_name, xml, self)
				results.append((invoice.name, total_mismatch(invoice) or ""))
			except Exception as e:
				frappe.db.rollback(save_point="import_sales_invoice")
				frappe.clear_messages()
				if not isinstance(e, frappe.ValidationError):
					frappe.log_error("Import Sales Invoice", reference_doctype=self.doctype, reference_name=self.name)
				results.append((None, f"{data['number']}: {cstr_error(e)}"))
		return results


def cstr_error(error: Exception) -> str:
	return frappe.utils.strip_html(str(error)) or type(error).__name__


def result_row(file_name: str, invoice: str | None, message: str) -> str:
	if invoice:
		result = "✅ " + get_link_to_form("Sales Invoice", invoice)
		if message:
			result += " ⚠️ " + escape_html(message)
	else:
		result = "❌ " + escape_html(message)
	return f"<p>{escape_html(file_name)}: {result}</p>"

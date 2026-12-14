"""Import Supplier Invoice: reading the XML (fictitious data)."""

import base64
import os
import tempfile
import zipfile

import frappe
from bs4 import BeautifulSoup
from frappe.tests import UnitTestCase
from frappe.utils import flt

from erpnext_italy.supplier_import import (
	cassa_lines,
	decode_xml,
	document_total,
	fix_zero_quantity,
	merge_zero_lines,
	read_files,
	set_vat_rate,
	vat_cost_account,
	vat_rates,
)
from erpnext_italy.utils.p7m import extract_xml_from_p7m, to_der

CASSA = (
	"<A><DatiCassaPrevidenziale><TipoCassa>TC01</TipoCassa><AlCassa>4.00</AlCassa>"
	"<ImportoContributoCassa>40.00</ImportoContributoCassa><AliquotaIVA>22.00</AliquotaIVA>"
	"</DatiCassaPrevidenziale></A>"
)
SUMMARY = (
	"<DatiRiepilogo><ImponibileImporto>1040.00</ImponibileImporto><Imposta>228.80</Imposta></DatiRiepilogo>"
)


def soup(text):
	return BeautifulSoup(text, "xml")


def signed(payload: bytes) -> bytes:
	from asn1crypto import cms

	data = cms.SignedData(
		dict(
			version="v1",
			digest_algorithms=[],
			encap_content_info=dict(content_type="data", content=payload),
			signer_infos=[],
		)
	)
	return cms.ContentInfo(dict(content_type="signed_data", content=data)).dump()


class FakeInvoice:
	def __init__(self, net, *amounts):
		self.net = net
		self.taxes = [frappe._dict(charge_type="Actual", rate=0, tax_amount=a) for a in amounts]

	def calculate_taxes_and_totals(self):
		for row in self.taxes:
			if row.charge_type == "On Net Total":
				row.tax_amount = flt(self.net * row.rate / 100, 2)


class TestSupplierImport(UnitTestCase):
	def test_vat_rates(self):
		rows = "".join(f"<DatiRiepilogo><AliquotaIVA>{r}</AliquotaIVA></DatiRiepilogo>" for r in ("22.00", "0.00"))
		self.assertEqual(vat_rates(soup(f"<A>{rows}</A>")), [22.0, 0.0])

	def test_vat_rate_keeps_the_xml_amount(self):
		for net, amounts, rates, expected in (
			(29.9, [6.58], [22.0], [("On Net Total", 22.0, 6.58)]),
			(-100, [-22.0], [22.0], [("On Net Total", 22.0, -22.0)]),
			# rounded differently by the supplier
			(29.9, [6.57], [22.0], [("Actual", 0, 6.57)]),
			(150, [22.0, 5.0], [22.0, 10.0], [("Actual", 0, 22.0), ("Actual", 0, 5.0)]),
			(300, [0], [0.0], [("Actual", 0, 0)]),
		):
			with self.subTest(net=net, amounts=amounts):
				invoice = FakeInvoice(net, *amounts)
				set_vat_rate(invoice, rates)
				self.assertEqual([(r.charge_type, r.rate, r.tax_amount) for r in invoice.taxes], expected)

	def test_cassa(self):
		self.assertEqual(
			cassa_lines(soup(CASSA)),
			[dict(description="Contributo cassa previdenziale TC01 4%", amount=40.0, vat_rate=22.0)],
		)
		self.assertEqual(cassa_lines(soup("<A/>")), [])

	def test_document_total(self):
		self.assertEqual(
			document_total(soup(f"<A><ImportoTotaleDocumento>99.50</ImportoTotaleDocumento>{SUMMARY}</A>")), 99.5
		)
		self.assertEqual(document_total(soup(f"<A>{SUMMARY}</A>")), 1268.8)
		self.assertIsNone(document_total(soup("<A/>")))

	def test_vat_goes_to_the_largest_line(self):
		rows = [
			dict(expense_account="A", cost_center="X", amount=10),
			dict(expense_account="B", cost_center="Y", amount=-50),
			dict(expense_account=None, amount=900),
		]
		self.assertEqual(vat_cost_account(rows), ("B", "Y"))
		self.assertEqual(vat_cost_account([]), (None, None))

	def test_encodings(self):
		text = '<?xml version="1.0" encoding="{0}"?><A>Società</A>'
		for encoding in ("UTF-8", "ISO-8859-1", "windows-1252", "utf-16"):
			with self.subTest(encoding):
				self.assertIn("Società", decode_xml(text.format(encoding).encode(encoding)))
		self.assertEqual(decode_xml(b"\xef\xbb\xbf<A/>"), "<A/>")

	def test_p7m(self):
		payload = "<A>Società</A>".encode()
		der = signed(payload)
		self.assertEqual(extract_xml_from_p7m(der), payload)
		self.assertEqual(extract_xml_from_p7m(base64.encodebytes(der)), payload)
		pem = b"-----BEGIN PKCS7-----\n" + base64.encodebytes(der) + b"-----END PKCS7-----\n"
		self.assertEqual(to_der(pem), der)

	def test_zip_or_single_file(self):
		with tempfile.TemporaryDirectory() as folder:
			single, archive = os.path.join(folder, "a.xml"), os.path.join(folder, "a.zip")
			with open(single, "wb") as f:
				f.write(b"<A/>")
			with zipfile.ZipFile(archive, "w") as zf:
				zf.writestr("one.xml", b"<B/>")
				zf.writestr("two.xml", b"<C/>")
				zf.writestr("__MACOSX/._one.xml", b"x")
			self.assertEqual([(n, read()) for n, read in read_files(single, "a.xml")], [("a.xml", b"<A/>")])
			self.assertEqual(
				[(n, read()) for n, read in read_files(archive, "a.zip")],
				[("one.xml", b"<B/>"), ("two.xml", b"<C/>")],
			)

	def test_zero_quantity(self):
		# a price with quantity 0 and total 0 must not become an amount
		for item, total, is_return, expected in (
			(dict(qty=0, rate=50), 0, False, dict(qty=1, rate=0)),
			(dict(qty=0, rate=0), 12.5, False, dict(qty=1, rate=12.5)),
			(dict(qty=0, rate=0), 12.5, True, dict(qty=-1, rate=12.5)),
			(dict(qty=3, rate=5), 15, False, dict(qty=3, rate=5)),
		):
			with self.subTest(item=item, total=total):
				fix_zero_quantity(item, total, is_return)
				self.assertEqual(item, expected)

	def test_zero_lines_become_description(self):
		def line(text, rate):
			return dict(description=text, qty=1, rate=rate)

		merged = merge_zero_lines([line("intro", 0), line("A", 10), line("note", 0), line("A", 0), line("B", 5)])
		self.assertEqual([(i["description"], i["rate"]) for i in merged], [("A\nintro\nnote", 10), ("B", 5)])
		only_zero = [line("free", 0)]
		self.assertEqual(merge_zero_lines(only_zero), only_zero)

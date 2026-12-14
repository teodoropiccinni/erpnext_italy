"""Import Supplier Invoice: reading the XML (fictitious data)."""

import base64

from bs4 import BeautifulSoup
from frappe.tests import UnitTestCase

from erpnext_italy.supplier_import import cassa_lines, decode_xml, document_total, vat_cost_account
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


class TestSupplierImport(UnitTestCase):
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

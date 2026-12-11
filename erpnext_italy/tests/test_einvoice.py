"""FatturaPA XML for RF19 invoices: formatting rules and the rendered document.

Set FATTURAPA_XSD to the path of Schema_del_file_xml_FatturaPA_v1.2.2.xsd (with
xmldsig-core-schema.xsd next to it, import pointed at the local file) to also
validate the rendered XML against the schema.
"""

import os
from xml.etree import ElementTree as ET

from frappe.tests import UnitTestCase

from erpnext_italy.einvoice import (
	NAMESPACE,
	amount,
	chunks,
	decimal8,
	latin,
	rate,
	render,
	strip_country,
	summarize,
)

LAW = "Art. 1, commi 54-89, L. 190/2014 - Regime forfettario"
BOLLO_LAW = "Esclusa art. 15"


def sample(**document):
	"""A fictitious RF19 invoice: 1000 fee, rivalsa 4%, stamp duty charged."""
	lines = [
		dict(no=1, item_code="CONS-622010", description="Consulenza informatica - dicembre", qty=10, uom="Ora",
			unit_price=100, total=1000, vat_rate=0, natura="N2.2"),
		dict(no=2, description="Imposta di bollo", qty=1, unit_price=2, total=2, vat_rate=0, natura="N1"),
	]
	cassa = [dict(type="TC22", rate=4, amount=40, base=1000, vat_rate=0, natura="N2.2")]
	data = dict(
		format="FPR12",
		progressive="00001",
		recipient_code="0000000",
		recipient_pec=None,
		transmitter=dict(country="IT", code="RSSMRA80A01H501U"),
		seller=dict(
			vat_country="IT", vat_code="01234567890", fiscal_code="RSSMRA80A01H501U", name="Mario Rossi",
			regime="RF19",
			address=dict(street="Via Roma 1", cap="00100", city="Roma", province="RM", country="IT"),
		),
		buyer=dict(
			vat_country="IT", vat_code="09876543210", name="Cliente Esempio S.r.l.",
			address=dict(street="Corso Italia 2", cap="20100", city="Milano", province="MI", country="IT"),
		),
		document=dict(
			type="TD01", currency="EUR", date="2026-12-15", number="ACC-SINV-2026-00001", bollo=2,
			cassa=cassa, total=1042, rounding=0, causale=chunks("Operazione in regime forfettario " * 10),
		),
		orders=[],
		linked=[],
		lines=lines,
		summary=summarize(lines, cassa, {"N2.2": LAW, "N1": BOLLO_LAW}),
		payment=dict(terms="TP02", details=[dict(mode="MP05", due_date="2027-01-15", amount=1042,
			iban="IT60X0542811101000000123456", abi="05428", cab="11101")]),
	)
	data["document"].update(document)
	return data


class TestFormatting(UnitTestCase):
	def test_amounts(self):
		self.assertEqual(amount(1042), "1042.00")
		self.assertEqual(amount(-40, sign=-1), "40.00")  # credit note
		self.assertEqual(amount(-0.001), "0.00")
		self.assertEqual(rate(4), "4.00")
		self.assertEqual(rate(0), "0.00")
		self.assertEqual(decimal8(10), "10.00")
		self.assertEqual(decimal8(33.333333333), "33.33333333")
		self.assertEqual(decimal8(12.5), "12.50")
		self.assertEqual(decimal8(-100, sign=-1), "100.00")

	def test_latin(self):
		self.assertEqual(latin("Caffè “speciale” – 10 €"), 'Caffè "speciale" - 10 EUR')
		self.assertEqual(latin("Žižek, Łódź"), "Zizek, ódz")  # Ł has no decomposition: dropped
		self.assertEqual(latin("  a \n b  "), "a b")
		self.assertEqual(latin("riga 1\n\n\nriga 2", multiline=True), "riga 1\nriga 2")
		self.assertEqual(latin("x" * 90, 80), "x" * 80)
		self.assertIsNone(latin("   "))
		self.assertIsNone(latin("😀"))

	def test_chunks(self):
		text = "parola " * 100
		parts = chunks(text)
		self.assertTrue(all(len(p) <= 200 for p in parts))
		self.assertEqual(" ".join(parts), text.strip())
		self.assertEqual(chunks("x" * 450), ["x" * 200, "x" * 200, "x" * 50])
		self.assertEqual(chunks(""), [])

	def test_strip_country(self):
		self.assertEqual(strip_country("IT 01234567890", "IT"), "01234567890")
		self.assertEqual(strip_country("01234567890", "IT"), "01234567890")
		self.assertEqual(strip_country("DE123456789", "DE"), "123456789")

	def test_summary_includes_cassa(self):
		data = sample()
		summary = {r["natura"]: r for r in data["summary"]}
		# SDI: ImponibileImporto = lines + ImportoContributoCassa of the same Natura
		self.assertEqual(summary["N2.2"]["taxable"], 1040)
		self.assertEqual(summary["N2.2"]["law"], LAW)
		self.assertEqual(summary["N1"]["taxable"], 2)
		self.assertTrue(all(r["tax"] == 0 for r in data["summary"]))
		self.assertTrue(all(r["vat_rate"] == "0.00" for r in data["summary"]))


class TestRender(UnitTestCase):
	def parse(self, data):
		xml = render(data)
		self.assertTrue(xml.startswith(b"<?xml version='1.0' encoding='UTF-8'?>"))
		return ET.fromstring(xml)

	def test_document(self):
		root = self.parse(sample())
		self.assertEqual(root.tag, f"{{{NAMESPACE}}}FatturaElettronica")
		self.assertEqual(root.get("versione"), "FPR12")
		self.assertEqual(root.findtext(".//CedentePrestatore/DatiAnagrafici/RegimeFiscale"), "RF19")

		dgd = root.find(".//DatiGeneraliDocumento")
		self.assertEqual(
			[el.tag for el in dgd],
			["TipoDocumento", "Divisa", "Data", "Numero", "DatiBollo", "DatiCassaPrevidenziale",
			"ImportoTotaleDocumento", "Causale", "Causale"],
		)
		cassa = dgd.find("DatiCassaPrevidenziale")
		self.assertEqual(
			[(el.tag, el.text) for el in cassa],
			[("TipoCassa", "TC22"), ("AlCassa", "4.00"), ("ImportoContributoCassa", "40.00"),
			("ImponibileCassa", "1000.00"), ("AliquotaIVA", "0.00"), ("Natura", "N2.2")],
		)
		self.assertEqual(dgd.findtext("DatiBollo/BolloVirtuale"), "SI")
		self.assertEqual(dgd.findtext("DatiBollo/ImportoBollo"), "2.00")
		self.assertEqual(dgd.findtext("ImportoTotaleDocumento"), "1042.00")

		lines = root.findall(".//DettaglioLinee")
		self.assertEqual([l.findtext("Natura") for l in lines], ["N2.2", "N1"])
		self.assertEqual(lines[0].findtext("PrezzoTotale"), "1000.00")
		self.assertEqual(lines[0].findtext("Quantita"), "10.00")
		self.assertIsNone(lines[1].find("CodiceArticolo"))

		summary = {r.findtext("Natura"): r for r in root.findall(".//DatiRiepilogo")}
		self.assertEqual(summary["N2.2"].findtext("ImponibileImporto"), "1040.00")
		self.assertEqual(summary["N2.2"].findtext("Imposta"), "0.00")
		self.assertEqual(summary["N2.2"].findtext("RiferimentoNormativo"), LAW)
		self.assertEqual(summary["N1"].findtext("ImponibileImporto"), "2.00")

		self.assertEqual(root.findtext(".//DatiPagamento/CondizioniPagamento"), "TP02")
		self.assertEqual(root.findtext(".//DettaglioPagamento/ImportoPagamento"), "1042.00")
		self.assertIsNone(root.find(".//IscrizioneREA"))

	def test_private_customer_and_no_bollo(self):
		data = sample(bollo=None)
		data["buyer"] = dict(
			vat_country="IT", fiscal_code="VRDLGU85M01F205Z", first_name="Luigi", last_name="Verdi",
			address=dict(street="Via Po 3", cap="10100", city="Torino", province="TO", country="IT"),
		)
		root = self.parse(data)
		ana = root.find(".//CessionarioCommittente/DatiAnagrafici")
		self.assertIsNone(ana.find("IdFiscaleIVA"))
		self.assertEqual(ana.findtext("CodiceFiscale"), "VRDLGU85M01F205Z")
		self.assertEqual(ana.findtext("Anagrafica/Nome"), "Luigi")
		self.assertIsNone(root.find(".//DatiBollo"))

	def test_xsd(self):
		path = os.environ.get("FATTURAPA_XSD")
		if not path:
			self.skipTest("FATTURAPA_XSD not set")
		from lxml import etree

		schema = etree.XMLSchema(etree.parse(path))
		for data in (sample(), sample(type="TD04", bollo=None)):
			doc = etree.fromstring(render(data))
			self.assertTrue(schema.validate(doc), schema.error_log)

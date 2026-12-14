"""Import Sales Invoice: reading the XML (fictitious data)."""

from frappe.tests import UnitTestCase

from erpnext_italy.sales_import import parse_invoices, split_lines


def line(description, total, qty=1, price=None, discount=""):
	return (
		f"<DettaglioLinee><Descrizione>{description}</Descrizione><Quantita>{qty}</Quantita>"
		f"<UnitaMisura>HH</UnitaMisura><PrezzoUnitario>{price or total}</PrezzoUnitario>{discount}"
		f"<PrezzoTotale>{total}</PrezzoTotale><AliquotaIVA>0.00</AliquotaIVA></DettaglioLinee>"
	)


def party(tag, code, name):
	return (
		f"<{tag}><DatiAnagrafici><IdFiscaleIVA><IdPaese>IT</IdPaese><IdCodice>{code}</IdCodice></IdFiscaleIVA>"
		f"<Anagrafica><Denominazione>{name}</Denominazione></Anagrafica></DatiAnagrafici>"
		"<Sede><Indirizzo>Via Roma</Indirizzo><NumeroCivico>1/A</NumeroCivico><CAP>00100</CAP>"
		f"<Comune>Roma</Comune><Provincia>RM</Provincia><Nazione>IT</Nazione></Sede></{tag}>"
	)


DISCOUNT = "<ScontoMaggiorazione><Tipo>SC</Tipo><Percentuale>10.00</Percentuale></ScontoMaggiorazione>"
XML = (
	'<FatturaElettronica xmlns="http://ivaservizi.agenziaentrate.gov.it/docs/xsd/fatture/v1.2">'
	'<FatturaElettronicaHeader xmlns=""><DatiTrasmissione><CodiceDestinatario>ABC1234</CodiceDestinatario>'
	f"</DatiTrasmissione>{party('CedentePrestatore', '1' * 11, 'Esempio')}"
	f"{party('CessionarioCommittente', '2' * 11, 'Cliente')}</FatturaElettronicaHeader>"
	'<FatturaElettronicaBody xmlns=""><DatiGenerali><DatiGeneraliDocumento><TipoDocumento>TD06</TipoDocumento>'
	"<Divisa>EUR</Divisa><Data>2026-03-01</Data><Numero>FPR 1/26</Numero><DatiBollo><BolloVirtuale>SI"
	"</BolloVirtuale><ImportoBollo>2.00</ImportoBollo></DatiBollo><ImportoTotaleDocumento>938.00"
	"</ImportoTotaleDocumento><Causale>Nota</Causale></DatiGeneraliDocumento></DatiGenerali><DatiBeniServizi>"
	f"{line('Consulenza', '900.00', 10, '100.00', DISCOUNT)}{line('Riaddebito imposta di bollo', '2.00')}"
	f"{line('Rivalsa INPS 4%', '36.00')}</DatiBeniServizi><DatiPagamento><DettaglioPagamento>"
	"<ModalitaPagamento>MP05</ModalitaPagamento><ImportoPagamento>938.00</ImportoPagamento>"
	"</DettaglioPagamento></DatiPagamento></FatturaElettronicaBody></FatturaElettronica>"
)


class TestSalesImport(UnitTestCase):
	def test_parse(self):
		(data,) = parse_invoices(XML)
		self.assertEqual((data["number"], data["date"], data["type"]), ("FPR 1/26", "2026-03-01", "TD06"))
		self.assertEqual((data["rivalsa"], data["bollo"], data["total"]), (36.0, 2.0, 938.0))
		self.assertEqual([(f["qty"], f["price"], f["discount"], f["total"]) for f in data["fees"]], [(10, 100, 10, 900)])
		self.assertEqual(data["buyer"]["vat_code"], "2" * 11)
		self.assertEqual(data["buyer"]["address_line1"], "Via Roma, 1/A")
		self.assertEqual(data["buyer"]["recipient_code"], "ABC1234")
		self.assertFalse(data["has_vat"])
		self.assertEqual(parse_invoices("<A/>"), [])

	def test_a_fee_that_mentions_bollo_or_rivalsa_is_a_fee(self):
		lines = [
			dict(description="Consulenza su imposta di bollo", total=500.0),
			dict(description="Consulenza su rivalsa INPS", total=400.0),
			dict(description="Nota", total=0.0),
		]
		fees, rivalsa, bollo = split_lines(lines, 2.0)
		self.assertEqual((len(fees), rivalsa, bollo), (2, 0, 0))
		self.assertTrue(fees[-1]["description"].endswith("\nNota"))

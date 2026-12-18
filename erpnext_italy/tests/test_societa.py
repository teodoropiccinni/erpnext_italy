"""Ordinary regime and società di capitali: chart variants, capital rules, VAT
templates, e-invoice with VAT and split payment, VAT settlement and IRES/IRAP."""

import os
from xml.etree import ElementTree as ET

from frappe.tests import UnitTestCase

from erpnext_italy.chart import build_tree, iter_accounts, load_chart
from erpnext_italy.einvoice import render, summarize
from erpnext_italy.societa import capital_error, is_capital_company, sole_member_warning
from erpnext_italy.tax_reports import due_date, f24_code, income_tax_rows, period_dates, vat_settlement_rows
from erpnext_italy.tests.test_einvoice import sample
from erpnext_italy.vat import natura_option, purchase_templates, sales_templates

RF01, RF19 = "RF01-Ordinario", "RF19-Regime forfettario"
ACCOUNTS = dict(debit="DEBIT", credit="CREDIT", split="SPLIT", split_reversal="SPLIT_REV")
SRL, DI = "SRL-Società a responsabilità limitata", "DI-Ditta individuale"


def by_number(tree):
	return {number: (name, node, group) for name, number, node, group in iter_accounts(tree)}


class TestChartVariants(UnitTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.template = load_chart("it_cee")
		cls.trees = {
			"forfettario": build_tree(cls.template, RF19, DI),
			"ordinary_sole": build_tree(cls.template, RF01, DI),
			"srl": build_tree(cls.template, RF01, SRL),
		}

	def test_forfettario_tree_is_the_base(self):
		self.assertEqual(self.trees["forfettario"], self.template["tree"])
		self.assertNotIn("3300605", by_number(self.trees["forfettario"]))

	def test_ordinary_vat_accounts(self):
		for key in ("ordinary_sole", "srl"):
			accounts = by_number(self.trees[key])
			for number in ("1220304", "3300605", "3300606", "3300609", "3300610"):
				self.assertIn(number, accounts, f"{key}: {number}")
			self.assertEqual(accounts["3300605"][1]["account_type"], "Tax")

	def test_srl_accounts(self):
		accounts = by_number(self.trees["srl"])
		self.assertEqual(accounts["21001"][0], "Capitale sociale")
		self.assertEqual(accounts["21003"][0], "Riserva legale")
		for number in ("10001", "33014", "3300607", "3300608", "54003", "54004", "51719"):
			self.assertIn(number, accounts)
		names = {v[0] for v in accounts.values()}
		for gone in ("Prelevamenti del titolare", "Contributi previdenziali del titolare",
			"Imposta sostitutiva regime forfettario", "Rivalsa INPS addebitata ai clienti"):
			self.assertNotIn(gone, names)
		# a sole trader keeps the owner's accounts
		self.assertEqual(by_number(self.trees["ordinary_sole"])["21001"][0], "Capitale netto del titolare")

	def test_every_variant_is_a_valid_chart(self):
		from erpnext.accounts.doctype.chart_of_accounts_importer.chart_of_accounts_importer import (
			get_mandatory_account_types,
		)

		for key, tree in self.trees.items():
			accounts = list(iter_accounts(tree))
			names = [a[0] for a in accounts]
			numbers = [a[1] for a in accounts]
			self.assertEqual(len(names), len(set(names)), f"{key}: duplicate names")
			self.assertEqual(len(numbers), len(set(numbers)), f"{key}: duplicate numbers")
			for root in tree.values():
				for name, number, _n, _g in iter_accounts({k: v for k, v in root.items() if isinstance(v, dict)}):
					self.assertTrue(number.startswith(root["account_number"]), f"{key}: {name} {number}")
			types = {a[2].get("account_type") for a in accounts if not a[3]}
			for required in get_mandatory_account_types():
				self.assertIn(required["account_type"], types, key)
			leaves = {a[1] for a in accounts if not a[3]}
			for field, number in self.template["company_defaults"].items():
				self.assertIn(number, leaves, f"{key}: {field} -> {number}")


class TestCapital(UnitTestCase):
	def test_capital_company(self):
		self.assertTrue(is_capital_company("SRLS-Società a responsabilità limitata semplificata"))
		self.assertTrue(is_capital_company(SRL))
		self.assertFalse(is_capital_company(DI))
		self.assertFalse(is_capital_company(None))

	def test_capital_limits(self):
		self.assertIsNone(capital_error("SRLS", 1))
		self.assertIsNone(capital_error("SRLS", 9999.99))
		self.assertIsNotNone(capital_error("SRLS", 10000))
		self.assertIsNone(capital_error("SRL", 10000))
		self.assertIsNone(capital_error("SRL", 0))  # not set yet
		self.assertIsNotNone(capital_error("SRL", 0.5))
		self.assertIsNotNone(capital_error("SPA", 49999))
		self.assertIsNone(capital_error("SPA", 50000))

	def test_sole_member_only_for_capital_companies(self):
		self.assertIsNotNone(sole_member_warning(DI, "SU-Socio Unico"))
		self.assertIsNotNone(sole_member_warning("SNC-Società in nome collettivo", "SM-Più Soci"))
		self.assertIsNone(sole_member_warning(SRL, "SU-Socio Unico"))
		self.assertIsNone(sole_member_warning(DI, None))
		self.assertIsNone(sole_member_warning(None, "SU-Socio Unico"))  # legal form not set yet


class TestVatTemplates(UnitTestCase):
	def test_sales(self):
		templates = {title: (rows, default) for title, rows, default in sales_templates(ACCOUNTS, "CC")}
		self.assertTrue(templates["IVA 22%"][1])
		split = templates["IVA 22% - scissione dei pagamenti"][0]
		self.assertEqual([r["rate"] for r in split], [22, -22])
		# ERPNext v16 keys item tax rates by account: the two rows need different accounts
		self.assertEqual([r["account_head"] for r in split], ["SPLIT", "SPLIT_REV"])
		exempt = templates["Esente art. 10"][0][0]
		self.assertEqual(exempt["rate"], 0)
		self.assertEqual(exempt["tax_exemption_reason"], "N4-Esenti")
		self.assertEqual(sum(1 for _r, d in templates.values() if d), 1)
		self.assertEqual(natura_option("N2.1")[:4], "N2.1")

	def test_purchase_reverse_charge_cancels_out(self):
		templates = {title: rows for title, rows, _d in purchase_templates(ACCOUNTS, "CC")}
		rows = templates["Reverse charge 22%"]
		self.assertEqual([(r["account_head"], r["add_deduct_tax"]) for r in rows], [("CREDIT", "Add"), ("DEBIT", "Deduct")])


class TestVatEInvoice(UnitTestCase):
	def vat_sample(self, split=False):
		lines = [
			dict(no=1, item_code="SRV", description="Servizio", qty=1, unit_price=1000, total=1000, vat_rate=22, tax=220),
			dict(no=2, description="Libro", qty=2, unit_price=50, total=100, vat_rate=4, tax=4),
			dict(no=3, description="Corso esente", qty=1, unit_price=200, total=200, vat_rate=0, natura="N4"),
		]
		data = sample(bollo=2, cassa=[], causale=[], total=1524)  # N4 line > 77.47: stamp duty declared
		data["seller"]["regime"] = "RF01"
		data["lines"] = lines
		data["summary"] = summarize(lines, [], {"N4": "Operazione esente art. 10 DPR 633/72"},
			collectability="S" if split else "I")
		data["payment"]["details"][0]["amount"] = 1300 if split else 1524
		return data

	def test_summary(self):
		summary = {(r["vat_rate"], r["natura"]): r for r in self.vat_sample()["summary"]}
		self.assertEqual(summary[("22.00", None)]["tax"], 220)
		self.assertEqual(summary[("22.00", None)]["collectability"], "I")
		self.assertEqual(summary[("4.00", None)]["taxable"], 100)
		self.assertIsNone(summary[("0.00", "N4")]["collectability"])

	def test_render_split_payment(self):
		root = ET.fromstring(render(self.vat_sample(split=True)))
		self.assertEqual(root.findtext(".//RegimeFiscale"), "RF01")
		esig = [r.findtext("EsigibilitaIVA") for r in root.iter("DatiRiepilogo")]
		self.assertEqual(esig, ["S", "S", None])
		self.assertEqual(root.findtext(".//ImportoTotaleDocumento"), "1524.00")
		self.assertEqual(root.findtext(".//ImportoPagamento"), "1300.00")

	def test_xsd(self):
		path = os.environ.get("FATTURAPA_XSD")
		if not path:
			self.skipTest("FATTURAPA_XSD not set")
		from lxml import etree

		schema = etree.XMLSchema(etree.parse(path))
		for split in (False, True):
			self.assertTrue(schema.validate(etree.fromstring(render(self.vat_sample(split)))), schema.error_log)


class TestTaxReports(UnitTestCase):
	def test_periods(self):
		self.assertEqual([str(d) for d in period_dates(2026, "Trimestrale", 1)], ["2026-01-01", "2026-03-31"])
		self.assertEqual([str(d) for d in period_dates(2028, "Mensile", 2)], ["2028-02-01", "2028-02-29"])
		self.assertEqual(f24_code("Mensile", 3), "6003")
		self.assertEqual(f24_code("Trimestrale", 2), "6032")
		self.assertEqual(f24_code("Trimestrale", 4), "6099")
		self.assertEqual(due_date(2026, "Mensile", 12), "16/01/2027")
		self.assertEqual(due_date(2026, "Trimestrale", 1), "16/05/2026")

	def amounts(self, rows):
		return {r["label"]: r["amount"] for r in rows}

	def test_quarterly_due_with_interest(self):
		rows = self.amounts(vat_settlement_rows(2200, 400, 0, year=2026, periodicity="Trimestrale", period=1, withheld=200))
		self.assertEqual(rows["Saldo del periodo"], 1800)
		self.assertEqual(rows["Interessi 1% (liquidazione trimestrale)"], 18)
		self.assertEqual(rows["IVA da versare"], 1818)
		self.assertEqual(rows["Ritenute d'acconto operate nel periodo"], 200)

	def test_credit_and_small_amounts(self):
		rows = self.amounts(vat_settlement_rows(220, 220, 0, year=2026, periodicity="Mensile", period=5))
		self.assertEqual(rows["Nessun importo da versare"], 0)
		self.assertEqual(str(rows["IVA detraibile (acquisti)"]), "-220.0")
		rows = self.amounts(vat_settlement_rows(100, 400, 0, year=2026, periodicity="Mensile", period=5))
		self.assertEqual(rows["Credito IVA da riportare"], 300)
		rows = self.amounts(vat_settlement_rows(120, 100, 0, year=2026, periodicity="Mensile", period=5))
		self.assertEqual(rows["IVA da riportare al periodo successivo"], 20)
		rows = self.amounts(vat_settlement_rows(500, 100, -300, year=2026, periodicity="Mensile", period=6))
		self.assertEqual(rows["Saldo del periodo"], 100)
		self.assertEqual(rows["IVA da versare"], 100)

	def test_income_taxes(self):
		rows = self.amounts(income_tax_rows(income=200000, expenses=150000, production_value=200000,
			production_costs=140000, irap_add_backs=30000, ires_advances=5000, irap_advances=1000))
		self.assertEqual(rows["Utile (perdita) ante imposte"], 50000)
		self.assertEqual(rows["IRES 24%"], 12000)
		self.assertEqual(rows["Saldo IRES"], 7000)
		self.assertEqual(rows["IRAP 3.9%"], 3510)  # (200000 - 140000 + 30000) * 3.9%
		self.assertEqual(rows["Saldo IRAP"], 2510)
		loss = self.amounts(income_tax_rows(income=1000, expenses=5000, production_value=1000,
			production_costs=5000, irap_add_backs=0, ires_advances=0, irap_advances=0))
		self.assertEqual(loss["IRES 24%"], 0)
		self.assertEqual(loss["IRAP 3.9%"], 0)

import frappe
from frappe.tests import UnitTestCase

from erpnext_italy import constants as c
from erpnext_italy.forfettario import (
	add_invoice_note,
	bollo_due,
	code,
	coefficient_for_ateco,
	has_note,
	is_forfettario,
	reduced_rate_allowed,
)


class TestForfettarioRules(UnitTestCase):
	def test_code(self):
		self.assertEqual(code("RF19-Regime forfettario (art.1, c.54-89, L. 190/2014)"), "RF19")
		self.assertEqual(code("N2.2-Non soggette - altri casi"), "N2.2")
		self.assertEqual(code(None), "")
		self.assertTrue(is_forfettario("RF19-Regime forfettario"))
		self.assertFalse(is_forfettario("RF01-Ordinario"))

	def test_coefficient_for_ateco(self):
		self.assertEqual(coefficient_for_ateco("62.01.00")[0], 67)  # software
		self.assertEqual(coefficient_for_ateco("62.20.10")[0], 67)  # IT consulting (ATECO 2025)
		self.assertEqual(coefficient_for_ateco("70.20.09")[0], 78)  # management consulting (ATECO 2025)
		self.assertEqual(coefficient_for_ateco("74.10.21")[0], 78)  # graphic design
		self.assertEqual(coefficient_for_ateco("47.81.01")[0], 40)  # street food sale
		self.assertEqual(coefficient_for_ateco("47.89.09")[0], 54)  # other street sale
		self.assertEqual(coefficient_for_ateco("46.18.99")[0], 62)  # trade intermediaries
		self.assertEqual(coefficient_for_ateco("47.11.10")[0], 40)  # retail
		self.assertEqual(coefficient_for_ateco("43.21.01")[0], 86)  # construction
		self.assertEqual(coefficient_for_ateco("68.20.01")[0], 86)  # real estate
		self.assertEqual(coefficient_for_ateco("56.10.11")[0], 40)  # restaurants
		self.assertIsNone(coefficient_for_ateco(""))
		self.assertIsNone(coefficient_for_ateco("x"))

	def test_reduced_rate(self):
		self.assertTrue(reduced_rate_allowed(2024, 2024))
		self.assertTrue(reduced_rate_allowed(2024, 2028))
		self.assertFalse(reduced_rate_allowed(2024, 2029))
		self.assertFalse(reduced_rate_allowed(2024, 2023))
		self.assertFalse(reduced_rate_allowed(0, 2026))

	def test_bollo_due(self):
		self.assertFalse(bollo_due(77.47, c.BOLLO_THRESHOLD))
		self.assertTrue(bollo_due(77.48, c.BOLLO_THRESHOLD))
		self.assertTrue(bollo_due(1000, c.BOLLO_THRESHOLD))

	def test_codes_fit_fatturapa(self):
		for value in c.NATURA_CODES:
			self.assertRegex(code(value), r"^N\d(\.\d)?$")
		for value in c.CASSA_TYPES:
			self.assertRegex(code(value), r"^TC\d\d$")
		self.assertLessEqual(len(c.FORFETTARIO_LAW_REFERENCE), 100)


class TestInvoiceNote(UnitTestCase):
	def test_note_split_into_paragraphs_counts_as_present(self):
		note = "Operazione ai sensi dell'art. 1, comma 58. Compenso non soggetto a ritenuta."
		split = (
			'<div class="ql-editor read-mode"><p>Operazione ai sensi dell&#39;art. 1, comma 58.</p>'
			"<p>Compenso non soggetto a ritenuta.</p></div>"
		)
		self.assertTrue(has_note(split, note))
		self.assertTrue(has_note(f"<p>{note}</p>", note))
		self.assertFalse(has_note("<p>Altre condizioni.</p>", note))
		self.assertFalse(has_note(None, note))

	def test_add_invoice_note_does_not_duplicate(self):
		note = "Operazione ai sensi dell'art. 1, comma 58. Compenso non soggetto a ritenuta."
		settings = frappe._dict(forfettario_invoice_note=note)

		doc = frappe._dict(terms="<p>Operazione ai sensi dell'art. 1, comma 58.</p><p>Compenso non soggetto a ritenuta.</p>")
		before = doc.terms
		add_invoice_note(doc, settings)
		self.assertEqual(doc.terms, before)

		doc = frappe._dict(terms="<p>Altre condizioni.</p>")
		add_invoice_note(doc, settings)
		self.assertEqual(doc.terms, f"<p>Altre condizioni.</p><p>{note}</p>")

		doc = frappe._dict(terms=None)
		add_invoice_note(doc, settings)
		self.assertEqual(doc.terms, f"<p>{note}</p>")


class TestQuotation(UnitTestCase):
	def test_quotation_follows_the_company_option(self):
		from unittest.mock import patch

		from erpnext_italy import forfettario as f

		calls = []
		for name in ("ensure_tax_rows", "apply_bollo", "add_invoice_note"):
			patch.object(f, name, lambda doc, settings, name=name: calls.append(name)).start()
		self.addCleanup(patch.stopall)
		doc = frappe._dict(company="X")
		for settings, expected in (
			(None, []),
			(frappe._dict(forfettario_on_quotations=0), []),
			(frappe._dict(forfettario_on_quotations=1), ["ensure_tax_rows", "apply_bollo", "add_invoice_note"]),
		):
			calls.clear()
			with patch.object(f, "get_settings", return_value=settings):
				f.quotation_before_validate(doc)
			self.assertEqual(calls, expected)

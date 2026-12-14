"""SDI recipient codes and the intermediary behind them."""

import re

import frappe
from frappe.tests import UnitTestCase

from erpnext_italy.intermediari import IntermediariFatturaPA
from erpnext_italy.intermediari.codici import get_intermediaries, identify, known_codes, validate_company


class TestCodici(UnitTestCase):
	def test_list(self):
		rows = get_intermediaries()
		self.assertEqual(len(rows), len({r["code"] for r in rows}))
		for row in rows:
			self.assertTrue(re.fullmatch(r"[A-Z0-9]{7}", row["code"]) and row["name"], row)
		# the integrated ones come first, and every provider is in the list
		providers = IntermediariFatturaPA.providers()
		self.assertEqual({r["provider"] for r in rows[: len(providers)]}, set(providers))
		for cls in providers.values():
			self.assertTrue(set(cls.recipient_codes) <= set(known_codes()))

	def test_identify(self):
		self.assertEqual(identify(" krrh6b9 ")["provider"], "Aruba")
		self.assertEqual(identify("A4707H7")["provider"], "Arxivar IX-FE")
		self.assertIsNone(identify("SUBM70N")["provider"])
		for unknown in ("0000000", "ZZZZZZZ", "", None):
			self.assertIsNone(identify(unknown))

	def test_company(self):
		doc = frappe._dict(sdi_recipient_code=" krrh6b9")
		validate_company(doc)
		self.assertEqual(doc.sdi_recipient_code, "KRRH6B9")
		self.assertRaises(frappe.ValidationError, validate_company, frappe._dict(sdi_recipient_code="KRRH6B"))
		validate_company(frappe._dict())

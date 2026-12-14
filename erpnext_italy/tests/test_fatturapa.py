"""FatturaPA versions: which one is in force, and what each XSD accepts."""

from frappe.tests import UnitTestCase

from erpnext_italy.fatturapa import FatturaPA
from erpnext_italy.tests.test_einvoice import sample


class TestFatturaPA(UnitTestCase):
	def test_abstract(self):
		self.assertRaises(TypeError, FatturaPA)

	def test_version_in_force(self):
		for day, version in (
			("2026-12-31", "1.9.1"),
			("2027-01-10", "1.9.1"),  # 1.10 starts on 11 January, not on 1 January
			("2027-01-11", "1.10"),
			("2027-12-31", "1.10"),
		):
			with self.subTest(day=day):
				self.assertEqual(FatturaPA.for_date(day).version, version)

	def test_rf21_only_from_1_10(self):
		data = sample()
		data["seller"]["regime"] = "RF21"
		old, new = FatturaPA.for_version("1.9.1"), FatturaPA.for_version("1.10")
		self.assertTrue(old.errors(old.render(data)))
		self.assertEqual(new.errors(new.render(data)), [])

	def test_errors(self):
		fattura = FatturaPA.for_version("1.10")
		self.assertTrue(fattura.errors(b"not xml"))
		data = sample()
		data["buyer"]["address"]["cap"] = "123"
		self.assertTrue(any("CAP" in e for e in fattura.errors(fattura.render(data))))

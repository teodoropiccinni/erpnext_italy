"""Series of the credit notes."""

from frappe.tests import UnitTestCase

from erpnext_italy.numbering import credit_note_series


class TestCreditNoteSeries(UnitTestCase):
	def test_italian_series(self):
		self.assertEqual(credit_note_series("Sales Invoice", ["FT-.YYYY.-", "NC-.YYYY.-"]), "NC-.YYYY.-")
		self.assertEqual(credit_note_series("Purchase Invoice", ["FA-.YYYY.-", "NCA-.YYYY.-"]), "NCA-.YYYY.-")

	def test_core_series(self):
		options = ["ACC-SINV-.YYYY.-", "ACC-SINV-RET-.YYYY.-"]
		self.assertEqual(credit_note_series("Sales Invoice", options), "ACC-SINV-RET-.YYYY.-")

	def test_no_credit_note_series(self):
		self.assertIsNone(credit_note_series("Sales Invoice", ["FT-.YYYY.-", ""]))

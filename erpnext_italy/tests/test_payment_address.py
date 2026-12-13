"""Default bank account on payment rows and Italian province names."""

from frappe.tests import UnitTestCase

from erpnext_italy.address import province_code
from erpnext_italy.payment import needs_default


class TestProvince(UnitTestCase):
	def test_names_core_misses(self):
		for state, expected in (("Torino", "TO"), (" torino ", "TO"), ("Reggio nell’Emilia", "RE")):
			self.assertEqual(province_code(state), expected)

	def test_unknown_names_are_left_to_core(self):
		for state in ("Milano", "", None):
			self.assertIsNone(province_code(state))


class TestDefaultBankAccount(UnitTestCase):
	def test_only_bank_transfers(self):
		self.assertTrue(needs_default("MP05-Bonifico", None, None, "A"))
		self.assertFalse(needs_default("MP01-Contanti", None, None, "A"))
		self.assertFalse(needs_default(None, None, None, "A"))

	def test_chosen_account_is_kept(self):
		self.assertFalse(needs_default("MP05-Bonifico", "Bank 2", "A", "A"))

	def test_account_of_another_company_is_replaced(self):
		self.assertTrue(needs_default("MP05-Bonifico", "Bank B", "B", "A"))

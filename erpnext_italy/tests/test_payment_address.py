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


class TestStandardCodes(UnitTestCase):
	def test_codes_exist_in_the_field(self):
		"""Every default is one of the options of core's field."""
		from unittest.mock import patch

		import frappe

		from erpnext_italy.payment import STANDARD_CODES, set_standard_codes

		options = "\n".join(f"MP{n:02d}-x" for n in range(1, 24))
		field = frappe._dict(options=options)
		rows = {"Cash": None, "Cheque": "MP02-x", "Credit Card": None}  # Bank Draft, Wire Transfer missing
		saved = {}
		meta = frappe._dict(get_field=lambda _f: field)

		def get_value(_dt, name, _fields, as_dict=False):
			return frappe._dict(name=name, mode_of_payment_code=rows[name]) if name in rows else None

		with (
			patch("frappe.get_meta", return_value=meta),
			patch("frappe.db.get_value", get_value),
			patch("frappe.db.set_value", lambda _dt, name, _f, value: saved.__setitem__(name, value)),
		):
			set_standard_codes()
		# a code already set is kept, missing records are skipped
		self.assertEqual(saved, {"Cash": "MP01-x", "Credit Card": "MP08-x"})
		self.assertEqual(len(set(STANDARD_CODES.values())), len(STANDARD_CODES))

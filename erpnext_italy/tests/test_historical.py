"""Historical Import: who sets the flag, and core's e-invoice hooks kept away from history."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from erpnext_italy import historical


class FakeController:
	"""Stands for the Sales Invoice controller: on_submit posts the GL entries."""

	def __init__(self, **values):
		self.__dict__.update(values)
		self.flags = frappe._dict()
		self.seen_on_submit = None

	def get(self, key, default=None):
		return self.__dict__.get(key, default)

	def on_submit(self):
		self.seen_on_submit = self.is_opening

	def validate_due_date(self):
		self.template_seen = self.payment_terms_template


class Invoice(historical.HistoricalInvoice, FakeController):
	pass


def fake_doc(new=True, saved=0, **values):
	doc = MagicMock()
	doc.get.side_effect = values.get
	doc.is_new.return_value = new
	doc.get_db_value.return_value = saved
	return doc


class TestPermission(UnitTestCase):
	def check(self, doc, roles):
		with patch.object(frappe, "get_roles", return_value=roles):
			historical.check_permission(doc)

	def test_system_manager_sets_the_flag(self):
		self.check(fake_doc(historical_import=1), ["System Manager"])

	def test_others_cannot_set_it(self):
		with self.assertRaises(frappe.PermissionError):
			self.check(fake_doc(historical_import=1), ["Accounts Manager"])
		with self.assertRaises(frappe.PermissionError):
			self.check(fake_doc(new=False, saved=0, historical_import=1), ["Accounts Manager"])

	def test_others_can_edit_a_historical_draft(self):
		self.check(fake_doc(new=False, saved=1, historical_import=1), ["Accounts User"])

	def test_flag_not_set(self):
		self.check(fake_doc(historical_import=0), ["Accounts User"])


class TestSubmit(UnitTestCase):
	def submit(self, invoice):
		"""Controller, then core's hook, then this app's first hook."""
		invoice.on_submit()
		seen_by_core = invoice.is_opening
		historical.restore_after_core(invoice)
		return seen_by_core

	def test_history_is_opening_for_core_only(self):
		invoice = Invoice(historical_import=1, is_opening="No")
		self.assertEqual(self.submit(invoice), "Yes")
		self.assertEqual(invoice.seen_on_submit, "No")  # GL entries posted as regular
		self.assertEqual(invoice.is_opening, "No")
		self.assertNotIn("historical_is_opening", invoice.flags)

	def test_regular_invoice_untouched(self):
		invoice = Invoice(historical_import=0, is_opening="No")
		self.assertEqual(self.submit(invoice), "No")
		self.assertEqual(invoice.is_opening, "No")


class TestValidateRegional(UnitTestCase):
	@patch("erpnext.regional.italy.utils.set_payment_schedule_swift_number")
	@patch("erpnext.regional.italy.utils.sales_invoice_validate")
	def test_history_skips_core_checks(self, core_checks, swift):
		historical.validate_regional(Invoice(historical_import=1))
		core_checks.assert_not_called()
		swift.assert_called_once()

		historical.validate_regional(Invoice(historical_import=0))
		core_checks.assert_called_once()


class TestDueDate(UnitTestCase):
	def test_history_keeps_its_due_dates(self):
		invoice = Invoice(historical_import=1, payment_terms_template="30 days")
		invoice.validate_due_date()
		self.assertIsNone(invoice.template_seen)  # core checks only against the posting date
		self.assertEqual(invoice.payment_terms_template, "30 days")

	def test_regular_invoice_checked_against_template(self):
		invoice = Invoice(historical_import=0, payment_terms_template="30 days")
		invoice.validate_due_date()
		self.assertEqual(invoice.template_seen, "30 days")

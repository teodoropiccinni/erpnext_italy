from frappe.tests import UnitTestCase

from erpnext_italy import constants as c
from erpnext_italy.chart import CHARTS, chart_allowed, iter_accounts, load_chart


class TestEBridgeChart(UnitTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.chart = load_chart("it_ebridge")
		cls.accounts = list(iter_accounts(cls.chart["tree"]))
		cls.leaves = {a[1] for a in cls.accounts if not a[3]}

	def test_registered(self):
		self.assertIn("it_ebridge", CHARTS)

	def test_roots(self):
		roots = {node["root_type"] for node in self.chart["tree"].values()}
		self.assertEqual(roots, {"Asset", "Liability", "Equity", "Income", "Expense"})

	def test_numbers_unique_and_nested(self):
		numbers = [a[1] for a in self.accounts if a[1]]
		self.assertEqual(len(numbers), len(set(numbers)), "duplicate account numbers")

		def walk(tree, parent=None):
			for name, node in tree.items():
				if not isinstance(node, dict):
					continue
				number = node.get("account_number")
				if parent and number:
					self.assertEqual(number.rsplit("/", 1)[0], parent, f"{name} {number} not under {parent}")
				walk(node, number)

		walk(self.chart["tree"])

	def test_mandatory_account_types(self):
		from erpnext.accounts.doctype.chart_of_accounts_importer.chart_of_accounts_importer import (
			get_mandatory_account_types,
		)

		types = {a[2].get("account_type") for a in self.accounts if not a[3]}
		for required in get_mandatory_account_types():
			self.assertIn(required["account_type"], types)

	def test_defaults_and_roles_point_to_leaves(self):
		for field, number in self.chart["company_defaults"].items():
			self.assertIn(number, self.leaves, f"company_defaults.{field} -> {number}")
		for cee, number in self.chart["number_map"].items():
			self.assertIn(number, self.leaves, f"number_map {cee} -> {number}")

	def test_roles_used_by_the_app_are_mapped(self):
		for number in (
			c.VAT_DEBIT_ACCOUNT,
			c.VAT_CREDIT_ACCOUNT,
			c.VAT_SETTLEMENT_ACCOUNT,
			c.SPLIT_VAT_ACCOUNT,
			c.SPLIT_REVERSAL_ACCOUNT,
			c.WITHHOLDING_ACCOUNT,
		):
			self.assertIn(number, self.chart["number_map"])

	def test_vat_roles_are_distinct(self):
		roles = [self.chart["number_map"][n] for n in (c.VAT_DEBIT_ACCOUNT, c.VAT_CREDIT_ACCOUNT, c.VAT_SETTLEMENT_ACCOUNT)]
		self.assertEqual(len(roles), len(set(roles)))

	def test_not_for_forfettario(self):
		self.assertFalse(chart_allowed(self.chart, "RF19-Regime forfettario"))
		self.assertTrue(chart_allowed(self.chart, "RF01-Ordinario"))
		self.assertTrue(chart_allowed(load_chart("it_cee"), "RF19-Regime forfettario"))

	def test_hrms_expense_claim_account_present(self):
		self.assertIn("Rimborsi spesa", [a[0] for a in self.accounts if not a[3]])

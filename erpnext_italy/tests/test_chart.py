from frappe.tests import UnitTestCase

from erpnext_italy.chart import iter_accounts, load_chart


class TestCEEChart(UnitTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.chart = load_chart("it_cee")
		cls.accounts = list(iter_accounts(cls.chart["tree"]))

	def test_roots(self):
		roots = {node["root_type"] for node in self.chart["tree"].values()}
		self.assertEqual(roots, {"Asset", "Liability", "Equity", "Income", "Expense"})

	def test_unique_names_and_numbers(self):
		names = [a[0] for a in self.accounts]
		numbers = [a[1] for a in self.accounts]
		self.assertEqual(len(names), len(set(names)), "duplicate account names")
		self.assertTrue(all(numbers), "every account has a number")
		self.assertEqual(len(numbers), len(set(numbers)), "duplicate account numbers")

	def test_numbers_nest(self):
		for name, node in self.chart["tree"].items():
			root = node["account_number"]
			for child_name, number, _node, _g in iter_accounts(
				{k: v for k, v in node.items() if isinstance(v, dict)}
			):
				self.assertTrue(number.startswith(root), f"{child_name} {number} outside {root}")

	def test_mandatory_account_types(self):
		from erpnext.accounts.doctype.chart_of_accounts_importer.chart_of_accounts_importer import (
			get_mandatory_account_types,
		)

		types = {a[2].get("account_type") for a in self.accounts if not a[3]}
		for required in get_mandatory_account_types():
			self.assertIn(required["account_type"], types)

	def test_defaults_point_to_leaves(self):
		leaves = {a[1] for a in self.accounts if not a[3]}
		for section in ("company_defaults", "forfettario_defaults"):
			for field, number in self.chart[section].items():
				self.assertIn(number, leaves, f"{section}.{field} -> {number}")

	def test_hrms_expense_claim_account_present(self):
		# HRMS looks the account up by its translated name (it: "Rimborsi spesa")
		self.assertIn("Rimborsi spesa", [a[0] for a in self.accounts if not a[3]])

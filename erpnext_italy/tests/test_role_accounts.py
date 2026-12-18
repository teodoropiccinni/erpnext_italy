"""Italian Tax Accounts on Company: the CEE accounts by default, any chart when set."""

from unittest.mock import patch

from frappe.tests import UnitTestCase

from erpnext_italy import chart
from erpnext_italy import constants as c
from erpnext_italy.tax_reports import vat_settlement_rows

X3 = {
	"vat_debit_account": "27480030 - IVA c/vendite - A",
	"vat_credit_account": "27480010 - IVA c/acquisti - A",
	"vat_settlement_account": "27470040 - IVA c/Erario - A",
}


def label(role):
	return role


class TestRoleAccount(UnitTestCase):
	def lookup(self, company_value, by_number):
		with (
			patch("frappe.get_cached_value", return_value=company_value),
			patch.object(chart, "account_by_number", side_effect=by_number) as numbers,
		):
			return chart.role_account("A", "vat_debit_account"), numbers

	def test_company_field_wins(self):
		account, numbers = self.lookup(X3["vat_debit_account"], lambda company, number: "CEE")
		self.assertEqual(account, X3["vat_debit_account"])
		numbers.assert_not_called()

	def test_cee_number_when_empty(self):
		account, numbers = self.lookup(None, lambda company, number: f"{number} - A")
		self.assertEqual(account, f"{c.VAT_DEBIT_ACCOUNT} - A")
		numbers.assert_called_once_with("A", c.VAT_DEBIT_ACCOUNT)

	def test_every_role_has_a_cee_number(self):
		self.assertEqual(set(c.VAT_ROLES) - set(c.ROLE_ACCOUNTS), set())
		self.assertEqual(len(set(c.ROLE_ACCOUNTS.values())), len(c.ROLE_ACCOUNTS))


@patch.object(chart, "role_label", side_effect=label)
class TestRoleAccountErrors(UnitTestCase):
	def test_valid(self, _label):
		values = {role: (account, "A", 0) for role, account in X3.items()}
		self.assertEqual(chart.role_account_errors("A", values), [])

	def test_other_company_and_group(self, _label):
		errors = chart.role_account_errors(
			"A", {"vat_debit_account": ("X", "B", 0), "vat_credit_account": ("2748", "A", 1)}
		)
		self.assertEqual(len(errors), 2)

	def test_split_rows_need_two_accounts(self, _label):
		values = {"split_vat_account": ("S", "A", 0), "split_reversal_account": ("S", "A", 0)}
		self.assertEqual(len(chart.role_account_errors("A", values)), 1)

	def test_withholding_may_share(self, _label):
		values = {"vat_settlement_account": ("E", "A", 0), "withholding_account": ("E", "A", 0)}
		self.assertEqual(chart.role_account_errors("A", values), [])


class TestSettlementNotes(UnitTestCase):
	def notes(self, accounts=None):
		rows = vat_settlement_rows(220, 100, 0, year=2027, periodicity="Mensile", period=1, accounts=accounts)
		return [row["note"] for row in rows[:3]]

	def test_company_accounts(self):
		self.assertEqual(self.notes(X3), list(X3.values()))

	def test_cee_default(self):
		self.assertEqual(self.notes()[0], "3300605 Erario c/IVA a debito")
		self.assertEqual(self.notes({"vat_debit_account": None})[0], "3300605 Erario c/IVA a debito")

from frappe.tests import UnitTestCase

from erpnext_italy.erpnext_italy.report.situazione_contabile.situazione_contabile import build_report


def account(name, parent, root_type, is_group=0):
	return dict(
		name=name, account_number=name, account_name=f"Conto {name}", parent_account=parent, root_type=root_type, is_group=is_group
	)


ACCOUNTS = [
	account("A", None, "Asset", 1),
	account("3", "A", "Asset", 1),
	account("3/15", "3", "Asset", 1),
	account("3/15/4", "3/15", "Asset"),
	account("3/15/104", "3/15", "Asset"),
	account("15/5/1", "A", "Asset"),
	account("L", None, "Liability", 1),
	account("22/5", "L", "Liability"),
	account("E", None, "Equity", 1),
	account("18/5/4", "E", "Equity"),
	account("I", None, "Income", 1),
	account("44/15/1", "I", "Income"),
	account("X", None, "Expense", 1),
	account("29/15/54", "X", "Expense"),
]


def lines(rows, prefix):
	return [r[f"{prefix}_code"] for r in rows if r.get(f"{prefix}_code")]


class TestSituazioneContabile(UnitTestCase):
	def test_sides_follow_the_balance(self):
		balances = {"3/15/4": 1000, "3/15/104": -400, "15/5/1": 100, "22/5": -50, "18/5/4": -500, "44/15/1": -900, "29/15/54": 750}
		rows, s = build_report(ACCOUNTS, balances)
		# the fondo (credit balance under an asset group) is printed among the passività,
		# and its groups appear on both sides with the amount of that side
		self.assertIn("3/15/104", lines(rows, "r"))
		self.assertIn("3", lines(rows, "l"))
		self.assertIn("3", lines(rows, "r"))
		right_3 = next(r for r in rows if r.get("r_code") == "3")
		self.assertEqual(right_3["r_amount"], 400)
		self.assertEqual(s["assets"], 1100)
		self.assertEqual(s["liabilities"], 950)
		self.assertEqual(s["result"], 150)
		self.assertEqual(s["earlier"], 0)
		profit = [r for r in rows if r.get("r_name") == "UTILE D'ESERCIZIO" or r.get("l_name") == "UTILE D'ESERCIZIO"]
		self.assertEqual(len(profit), 2)  # under the passività and under the costi

	def test_loss(self):
		balances = {"15/5/1": 100, "18/5/4": -300, "44/15/1": -100, "29/15/54": 300}
		rows, s = build_report(ACCOUNTS, balances)
		self.assertEqual(s["result"], -200)
		loss = [r for r in rows if "PERDITA D'ESERCIZIO" in (r.get("l_name"), r.get("r_name"))]
		self.assertEqual(loss[0].get("l_amount"), 200)  # balance sheet: left
		self.assertEqual(loss[1].get("r_amount"), 200)  # profit and loss: right

	def test_earlier_years_not_closed(self):
		# balance sheet holds 100 more than this period's result
		balances = {"15/5/1": 300, "18/5/4": -50, "44/15/1": -400, "29/15/54": 250}
		rows, s = build_report(ACCOUNTS, balances)
		self.assertEqual(s["result"], 150)
		self.assertEqual(s["earlier"], 100)

	def test_depth_and_zero(self):
		balances = {"3/15/4": 10, "29/15/54": 10, "44/15/1": -20}
		rows, _ = build_report(ACCOUNTS, balances, max_depth=1)
		self.assertNotIn("3/15/4", lines(rows, "l"))
		self.assertIn("3", lines(rows, "l"))
		rows, _ = build_report(ACCOUNTS, balances, show_zero=True)
		self.assertIn("22/5", lines(rows, "r"))
		rows, _ = build_report(ACCOUNTS, balances)
		self.assertNotIn("22/5", lines(rows, "r"))

"""SDI reconciliation: matching rules (fictitious data)."""

from frappe.tests import UnitTestCase

from erpnext_italy.erpnext_italy.report.riconciliazione_fatture_sdi.riconciliazione_fatture_sdi import (
	BOTH,
	CHECK,
	ONLY_ERP,
	ONLY_SDI,
	compare,
)


def row(name, number, date="2026-05-01", total=100.0, tax_id="IT01234567890", **extra):
	return dict(name=name, number=number, date=date, total=total, tax_id=tax_id, **extra)


class TestRiconciliazione(UnitTestCase):
	def results(self, sdi, erp, with_party=True):
		rows = compare(sdi, erp, with_party)
		return {((r["sdi"] or {}).get("name"), (r["erp"] or {}).get("name")): r["result"] for r in rows}

	def test_both_ways(self):
		sdi = [row("s1", "A 1"), row("s2", "A2"), row("s3", "A3", total=90)]
		erp = [row("e1", "a1", tax_id="01234567890"), row("e3", "A3"), row("e4", "A4")]
		self.assertEqual(
			self.results(sdi, erp),
			{("s1", "e1"): BOTH, ("s2", None): ONLY_SDI, ("s3", "e3"): CHECK, (None, "e4"): ONLY_ERP},
		)

	def test_same_number(self):
		"""Another supplier, or another year, is another invoice."""
		self.assertEqual(
			self.results([row("s1", "1")], [row("e1", "1", tax_id="IT09876543210"), row("e2", "1", date="2025-05-01")]),
			{("s1", None): ONLY_SDI, (None, "e1"): ONLY_ERP, (None, "e2"): ONLY_ERP},
		)

	def test_one_to_one(self):
		"""A duplicate on one side is not hidden; a saved link wins over the number."""
		self.assertEqual(
			self.results([row("s1", "1"), row("s2", "1")], [row("e1", "1")]),
			{("s1", "e1"): BOTH, ("s2", None): ONLY_SDI},
		)
		self.assertEqual(self.results([row("s1", "X", linked="e1")], [row("e1", "1")]), {("s1", "e1"): BOTH})

	def test_sales_ignore_the_customer(self):
		self.assertEqual(self.results([row("s", "F 1")], [row("e", "F 1", tax_id=None)], False), {("s", "e"): BOTH})

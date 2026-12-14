"""Reading times of a provider."""

from datetime import datetime

import frappe
from frappe.tests import UnitTestCase

from erpnext_italy.intermediari.schedule import AT_TIMES, EVERY_HOURS, MANUALLY, next_read, parse_times


def at(text):
	return datetime.strptime(text, "%Y-%m-%d %H:%M")


class TestSchedule(UnitTestCase):
	def test_parse_times(self):
		text = [t.strftime("%H:%M") for t in parse_times("19:00, 8:00;13.30\n08:00")]
		self.assertEqual(text, ["08:00", "13:30", "19:00"])
		for wrong in ("", "8", "24:00", "10:60", "abc"):
			with self.subTest(wrong=wrong):
				self.assertRaises(frappe.ValidationError, parse_times, wrong)

	def test_next_read(self):
		times = dict(read_schedule=AT_TIMES, read_times="08:00, 13:30")
		for values, now, expected in (
			(times, "2026-12-14 07:00", at("2026-12-14 08:00")),
			(times, "2026-12-14 08:00", at("2026-12-14 13:30")),
			(times, "2026-12-31 20:00", at("2027-01-01 08:00")),
			(dict(read_schedule=EVERY_HOURS, read_every_hours=6), "2026-12-14 20:00", at("2026-12-15 02:00")),
			(dict(read_schedule=MANUALLY), "2026-12-14 20:00", None),
			(dict(times, enabled=0), "2026-12-14 07:00", None),
		):
			with self.subTest(values=values, now=now):
				settings = frappe._dict(dict(enabled=1) | values)
				self.assertEqual(next_read(settings, at(now)), expected)

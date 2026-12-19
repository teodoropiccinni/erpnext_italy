"""Reading times of a provider."""

from datetime import datetime

import frappe
from frappe.tests import UnitTestCase

from erpnext_italy.intermediari.schedule import AT_TIMES, EVERY_HOURS, MANUALLY, WEEKLY, next_read, parse_times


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

	def test_weekly(self):
		"""Monday at 08:00 (2026-12-14 and 21 are Mondays)."""
		monday = dict(enabled=1, read_schedule=WEEKLY, read_weekday="Monday", read_times="08:00")
		for now, expected in (
			("2026-12-14 07:00", "2026-12-14 08:00"),  # that day, still ahead
			("2026-12-14 08:00", "2026-12-21 08:00"),  # just done: next week
			("2026-12-19 10:00", "2026-12-21 08:00"),  # Saturday
			("2026-12-31 20:00", "2027-01-04 08:00"),  # across the year
		):
			with self.subTest(now=now):
				self.assertEqual(next_read(frappe._dict(monday), at(now)), at(expected))
		two = frappe._dict(monday, read_weekday="Saturday", read_times="18:00, 9:00")
		self.assertEqual(next_read(two, at("2026-12-19 10:00")), at("2026-12-19 18:00"))
		self.assertEqual(next_read(two, at("2026-12-19 18:00")), at("2026-12-26 09:00"))

	def test_skip_weekends(self):
		"""Every day at 08:00 and 18:00, Monday to Friday (2026-12-18 is a Friday)."""
		weekdays = frappe._dict(enabled=1, read_schedule=AT_TIMES, read_times="08:00, 18:00", read_skip_weekends=1)
		for now, expected in (
			("2026-12-17 20:00", "2026-12-18 08:00"),  # Thursday evening: Friday
			("2026-12-18 10:00", "2026-12-18 18:00"),  # Friday, still ahead
			("2026-12-18 18:00", "2026-12-21 08:00"),  # Friday evening: Monday
			("2026-12-19 07:00", "2026-12-21 08:00"),  # Saturday
			("2026-12-20 23:00", "2026-12-21 08:00"),  # Sunday
		):
			with self.subTest(now=now):
				self.assertEqual(next_read(weekdays, at(now)), at(expected))
		every_day = frappe._dict(weekdays, read_skip_weekends=0)
		self.assertEqual(next_read(every_day, at("2026-12-18 18:00")), at("2026-12-19 08:00"))

"""When the invoices are read from a provider: every X hours, every day at set times (weekends included or not), or one day a week at set times."""

import re
from datetime import datetime, time, timedelta

import frappe
from frappe import _
from frappe.utils import cint, cstr

MANUALLY, EVERY_HOURS, AT_TIMES = "Manually", "Every X Hours", "Every Day at Set Times"
WEEKLY = "Every Week at Set Times"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def parse_times(text) -> list[time]:
	"""'19:00, 8:00' -> [08:00, 19:00]. Commas, semicolons, spaces or new lines."""
	times = set()
	for part in filter(None, re.split(r"[,;\s]+", cstr(text))):
		match = re.fullmatch(r"(\d{1,2})[:.](\d{2})", part)
		if not match or int(match[1]) > 23 or int(match[2]) > 59:
			frappe.throw(_("{0} is not a time: write it as 08:30.").format(part))
		times.add(time(int(match[1]), int(match[2])))
	if not times:
		frappe.throw(_("Enter at least one time, e.g. 08:00, 13:30."))
	return sorted(times)


def next_read(settings, now: datetime) -> datetime | None:
	"""First read after `now`; None when it is started by hand."""
	if not cint(settings.enabled):
		return None
	if settings.read_schedule == EVERY_HOURS:
		return now + timedelta(hours=cint(settings.read_every_hours))
	if settings.read_schedule == AT_TIMES:
		times = parse_times(settings.read_times)
		# today if a time is still ahead, else the next day; Friday evening jumps to Monday
		for offset in range(4):
			day = now.date() + timedelta(days=offset)
			if cint(settings.read_skip_weekends) and day.weekday() >= 5:
				continue
			later = [datetime.combine(day, t) for t in times if datetime.combine(day, t) > now]
			if later:
				return later[0]
	if settings.read_schedule == WEEKLY:
		times = parse_times(settings.read_times)
		weekday = WEEKDAYS.index(settings.read_weekday or WEEKDAYS[0])
		# today if a time is still ahead, else the same day next week (8 days cover both)
		for offset in range(8):
			day = now.date() + timedelta(days=offset)
			if day.weekday() == weekday:
				later = [datetime.combine(day, t) for t in times if datetime.combine(day, t) > now]
				if later:
					return later[0]
	return None

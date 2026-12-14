"""When the invoices are read from a provider: every X hours, or every day at set times."""

import re
from datetime import datetime, time, timedelta

import frappe
from frappe import _
from frappe.utils import cint, cstr

MANUALLY, EVERY_HOURS, AT_TIMES = "Manually", "Every X Hours", "Every Day at Set Times"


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
		today = [datetime.combine(now.date(), t) for t in times]
		return next((t for t in today if t > now), today[0] + timedelta(days=1))
	return None

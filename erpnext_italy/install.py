import frappe


def after_install():
	setup_all()


def after_migrate():
	setup_all()


def setup_all():
	ensure_core_italy_setup()

	from erpnext_italy.setup import setup

	setup()


def ensure_core_italy_setup():
	"""Make sure core's Italian custom fields exist (ours are inserted after them).

	ERPNext creates them only when a company with country Italy is set up; a site
	that installs this app first, or whose Italian company predates a core change,
	would miss them. create_custom_fields is idempotent (update=True).
	"""
	if not frappe.db.exists("Company", {"country": "Italy"}):
		return

	from erpnext.regional.italy.setup import make_custom_fields

	make_custom_fields(update=True)

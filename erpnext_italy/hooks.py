app_name = "erpnext_italy"
app_title = "ERPNext Italy"
app_publisher = "Frappe Technologies"
app_description = "Italian regional extensions for ERPNext v16 (e-invoicing, SDI import)"
app_email = "contact@frappe.io"
app_license = "GPL-3.0-only"

required_apps = ["frappe/erpnext"]

# ERPNext v16 core still ships the Italian regional module
# (erpnext/regional/italy: custom fields, FatturaPA XML on Sales Invoice submit,
# Import Supplier Invoice, Electronic Invoice Register). This app does not
# duplicate it: core's doc_events already run, and a second copy here would
# generate every e-invoice twice. Changes to core behaviour go through
# `regional_overrides` (the last app installed wins, see erpnext.allow_regional).

# Installation
# ------------

after_install = "erpnext_italy.install.after_install"
after_migrate = "erpnext_italy.install.after_migrate"

# Regional overrides
# ------------------
# regional_overrides = {
# 	"Italy": {
# 		"erpnext.controllers.accounts_controller.validate_regional": "erpnext_italy....",
# 		"erpnext.controllers.taxes_and_totals.update_itemised_tax_data": "erpnext_italy....",
# 	}
# }

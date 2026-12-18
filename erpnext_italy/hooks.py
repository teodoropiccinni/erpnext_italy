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

# Regime forfettario configurator (Company) and invoice automation
# ----------------------------------------------------------------

doctype_js = {
	"Company": ["public/js/codici_sdi.js", "public/js/company.js"],
	"Intermediario FatturaPA": "public/js/codici_sdi.js",
	"Sales Invoice": "public/js/sales_invoice.js",
}

doctype_list_js = {
	"Sales Invoice": "public/js/invoice_list.js",
	"Purchase Invoice": "public/js/invoice_list.js",
}

doc_events = {
	"Company": {
		"validate": [
			"erpnext_italy.forfettario.validate_company",
			"erpnext_italy.societa.validate_company",
			"erpnext_italy.intermediari.codici.validate_company",
			"erpnext_italy.chart.validate_role_accounts",
		],
	},
	# after core's set_state_code
	"Address": {"validate": "erpnext_italy.address.set_state_code"},
	"Purchase Invoice": {
		"before_insert": "erpnext_italy.numbering.invoice_before_insert",
		"before_validate": "erpnext_italy.historical.check_permission",
	},
	"Sales Invoice": {
		"before_insert": "erpnext_italy.numbering.invoice_before_insert",
		"before_validate": [
			"erpnext_italy.historical.check_permission",
			"erpnext_italy.forfettario.sales_invoice_before_validate",
			"erpnext_italy.vat.sales_invoice_before_validate",
		],
		"validate": "erpnext_italy.payment.sales_invoice_validate",
		"before_submit": [
			"erpnext_italy.sales_import.sales_invoice_before_submit",
			"erpnext_italy.forfettario.sales_invoice_before_submit",
		],
		# after core's on_submit (erpnext is installed first): our XML replaces core's file.
		# restore_after_core must stay first: see erpnext_italy.historical
		"on_submit": [
			"erpnext_italy.historical.restore_after_core",
			"erpnext_italy.einvoice.sales_invoice_on_submit",
		],
		"before_cancel": "erpnext_italy.sdi.sales_invoice_before_cancel",
	},
	"Quotation": {"before_validate": "erpnext_italy.forfettario.quotation_before_validate"},
	"Payment Entry": {
		"before_submit": "erpnext_italy.forfettario.payment_entry_before_submit",
	},
}

# Import Supplier Invoice: signed files, cassa, VAT as cost (RF19), province, total check
extend_doctype_class = {
	"Import Supplier Invoice": "erpnext_italy.supplier_import.ItalianImportSupplierInvoice",
	# Historical Import: core's e-invoice hook must not run on history; due dates as issued
	"Sales Invoice": "erpnext_italy.historical.HistoricalInvoice",
	"Purchase Invoice": "erpnext_italy.historical.HistoricalDueDate",
}

# Sales Invoice "Generate E-Invoice" button: Italian companies get erpnext_italy.einvoice
override_whitelisted_methods = {
	"erpnext.regional.italy.utils.generate_single_invoice": "erpnext_italy.einvoice.generate_single_invoice",
}

# SDI intermediaries: status of sent invoices, received invoices (never sends)
scheduler_events = {
	# each provider has its own times: this only starts the reads that are due
	"cron": {"*/5 * * * *": ["erpnext_italy.sdi.start_due_reads"]},
}

# Regional overrides
# ------------------
# the last app installed wins (erpnext.allow_regional)
regional_overrides = {
	"Italy": {
		# core's e-invoice checks, skipped on Historical Import invoices
		"erpnext.controllers.accounts_controller.validate_regional": "erpnext_italy.historical.validate_regional",
	}
}

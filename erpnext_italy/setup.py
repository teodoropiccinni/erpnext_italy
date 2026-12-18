"""Custom fields and property setters added on top of core's Italian setup."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

from erpnext_italy import constants as c

RF19 = "eval:(doc.fiscal_regime || '').startsWith('RF19')"
IS_ADMIN = "frappe.user.has_role('System Manager')"
NOT_RF19 = "eval:doc.country === 'Italy' && !(doc.fiscal_regime || '').startsWith('RF19')"
ROLE_ACCOUNT_LABELS = {
	"vat_debit_account": ("VAT on Sales Account", "Default: 3300605 Erario c/IVA a debito."),
	"vat_credit_account": ("VAT on Purchases Account", "Default: 1220304 Erario c/IVA a credito."),
	"vat_settlement_account": ("VAT Settlement Account", "Default: 3300606 Erario c/liquidazione IVA."),
	"split_vat_account": (
		"Split Payment VAT Account",
		"VAT row of split payment invoices. Default: 3300609 Erario c/IVA in scissione dei pagamenti.",
	),
	"split_reversal_account": (
		"Split Payment Reversal Account",
		"Opposite row of split payment invoices. Default: 3300610 IVA in scissione dei pagamenti a carico dell'ente.",
	),
	"withholding_account": ("Withholding Tax Account", "Default: 3300602 Erario c/ritenute da versare."),
}


def role_account_fields() -> list[dict]:
	"""Company: accounts of the VAT and withholding roles (c.ROLE_ACCOUNTS)."""
	fields = [
		dict(
			fieldname="sb_tax_accounts",
			label="Italian Tax Accounts",
			fieldtype="Section Break",
			insert_after="sdi_intermediaries_html",
			depends_on=NOT_RF19,
			collapsible=1,
			description="Leave empty with the Italian CEE chart of accounts: its accounts are used. "
			"Set them when the company keeps another chart.",
		)
	]
	previous = "sb_tax_accounts"
	for i, role in enumerate(c.ROLE_ACCOUNTS):
		if i == 3:
			fields.append(dict(fieldname="cb_tax_accounts", fieldtype="Column Break", insert_after=previous))
			previous = "cb_tax_accounts"
		label, description = ROLE_ACCOUNT_LABELS[role]
		fields.append(
			dict(
				fieldname=role,
				label=label,
				fieldtype="Link",
				options="Account",
				insert_after=previous,
				print_hide=1,
				description=description,
			)
		)
		previous = role
	return fields


def historical_import_field(insert_after: str) -> dict:
	"""Set by the System Manager who loads the invoices of a previous system."""
	return dict(
		fieldname="historical_import",
		label="Historical Import",
		fieldtype="Check",
		insert_after=insert_after,
		no_copy=1,
		set_only_once=1,
		print_hide=1,
		depends_on=f"eval:doc.historical_import || {IS_ADMIN}",
		read_only_depends_on=f"eval:!{IS_ADMIN}",
		description="Issued and recorded by a previous system: posted to the ledgers only. "
		"No e-invoice is created or sent, and the number, rows and bank details are kept as imported.",
	)


RIVALSA = RF19 + " && doc.rivalsa_enabled"
BOLLO = RF19 + " && doc.bollo_auto"


def get_custom_fields():
	return {
		"Company": [
			dict(
				fieldname="legal_form",
				label="Legal Form",
				fieldtype="Select",
				options="\n" + "\n".join(c.LEGAL_FORMS),
				insert_after="vat_collectability",
				print_hide=1,
			),
			dict(
				fieldname="separate_credit_note_series",
				label="Separate Numbering for Credit Notes",
				fieldtype="Check",
				default="1",
				insert_after="legal_form",
				print_hide=1,
				description="Credit notes take their own series (NC- for customers, NCA- for suppliers). "
				"When off, they take the next invoice number.",
			),
			dict(
				fieldname="sales_invoice_series",
				label="Sales Invoice Series (temporary)",
				fieldtype="Data",
				insert_after="separate_credit_note_series",
				print_hide=1,
				description="To finish a year with the numbers used before ERPNext, e.g. 'FPR .#./26' for FPR 8/26. "
				"Empty: the series of the Sales Invoice.",
			),
			dict(
				fieldname="sales_invoice_series_until",
				label="Use It Until",
				fieldtype="Date",
				insert_after="sales_invoice_series",
				depends_on="sales_invoice_series",
				mandatory_depends_on="sales_invoice_series",
				print_hide=1,
				description="Last posting date with this series.",
			),
			dict(
				fieldname="italian_chart",
				label="Italian Chart of Accounts",
				fieldtype="Select",
				options="\nit_cee\nit_ebridge",
				insert_after="sales_invoice_series_until",
				read_only=1,
				print_hide=1,
				description="Set by Create > Apply Italian Chart of Accounts. it_cee: CEE chart (artt. 2424-2425 c.c.); "
				"it_ebridge: mastro / conto / sottoconto as in eBridge (Buffetti).",
			),
			# ----- SDI -----
			dict(
				fieldname="sb_sdi",
				label="SDI",
				fieldtype="Section Break",
				insert_after="liquidation_state",
				depends_on="eval:doc.country === 'Italy'",
				print_hide=1,
			),
			dict(
				fieldname="sdi_recipient_code",
				label="SDI Recipient Code",
				fieldtype="Autocomplete",
				insert_after="sb_sdi",
				print_hide=1,
				description="The code (codice destinatario) given to the suppliers. Search by code or intermediary.",
			),
			dict(fieldname="cb_sdi", fieldtype="Column Break", insert_after="sdi_recipient_code", print_hide=1),
			dict(
				fieldname="sdi_intermediaries_html",
				fieldtype="HTML",
				insert_after="cb_sdi",
				print_hide=1,
			),
			# ----- Italian Tax Accounts (every regime but RF19) -----
			*role_account_fields(),
			# ----- Regime forfettario (shown only for RF19) -----
			dict(
				fieldname="sb_forfettario",
				label="Regime Forfettario",
				fieldtype="Section Break",
				insert_after="withholding_account",
				depends_on=RF19,
				collapsible=1,
			),
			dict(
				fieldname="forfettario_start_year",
				label="Start Year of the Activity",
				fieldtype="Int",
				insert_after="sb_forfettario",
				mandatory_depends_on=RF19,
				description="Year the activity started: the 5% rate applies to it and the following four years.",
			),
			dict(
				fieldname="forfettario_rate",
				label="Substitute Tax Rate (%)",
				fieldtype="Select",
				options="\n".join(c.FORFETTARIO_RATES),
				insert_after="forfettario_start_year",
				mandatory_depends_on=RF19,
			),
			dict(
				fieldname="ateco_code",
				label="ATECO Code",
				fieldtype="Data",
				insert_after="forfettario_rate",
				length=10,
				description="Primary activity. With several activities it is taken from the Activities table.",
			),
			dict(
				fieldname="forfettario_coefficient",
				label="Profitability Coefficient (%)",
				fieldtype="Percent",
				insert_after="ateco_code",
				description="Coefficiente di redditività (L. 190/2014, allegato 4). Filled from the ATECO code when empty.",
			),
			dict(
				fieldname="sb_forfettario_activities",
				label="Activities (ATECO)",
				fieldtype="Section Break",
				insert_after="forfettario_invoice_note",
				depends_on=RF19,
			),
			dict(
				fieldname="forfettario_activities",
				label="Activities",
				fieldtype="Table",
				options="Forfettario Activity",
				insert_after="sb_forfettario_activities",
				description="One row per ATECO code. With codes in different coefficient groups, the revenue of each "
				"activity must be kept apart: each row has its own income account.",
			),
			dict(
				fieldname="forfettario_revenue_limit",
				label="Revenue Limit",
				fieldtype="Currency",
				insert_after="forfettario_coefficient",
				default=str(c.FORFETTARIO_REVENUE_LIMIT),
				description="Warn when the year's invoiced revenue goes over it. Over 100,000 the regime ends immediately.",
			),
			dict(fieldname="cb_forfettario1", fieldtype="Column Break", insert_after="forfettario_revenue_limit"),
			dict(
				fieldname="forfettario_natura",
				label="VAT Nature (Natura)",
				fieldtype="Select",
				options="\n".join(c.NATURA_CODES),
				insert_after="cb_forfettario1",
				default=c.NATURA_FORFETTARIO,
			),
			dict(
				fieldname="forfettario_vat_account",
				label="VAT Account for the 0% Row",
				fieldtype="Link",
				options="Account",
				insert_after="forfettario_natura",
				mandatory_depends_on=RF19,
				description="Tax account used by the 0% VAT row that carries the Natura on invoices.",
			),
			dict(
				fieldname="forfettario_law_reference",
				label="Law Reference",
				fieldtype="Data",
				length=100,
				insert_after="forfettario_vat_account",
				default=c.FORFETTARIO_LAW_REFERENCE,
				description="<RiferimentoNormativo> on the VAT summary, at most 100 characters.",
			),
			dict(
				fieldname="forfettario_invoice_note",
				label="Invoice Note",
				fieldtype="Small Text",
				insert_after="forfettario_law_reference",
				default=c.FORFETTARIO_INVOICE_NOTE,
				description="Wording required on every forfettario invoice.",
			),
			# ----- Rivalsa INPS -----
			dict(
				fieldname="sb_forfettario_rivalsa",
				label="Social Security Surcharge (Rivalsa)",
				fieldtype="Section Break",
				insert_after="forfettario_activities",
				depends_on=RF19,
				collapsible=1,
			),
			dict(
				fieldname="rivalsa_enabled",
				label="Charge Social Security Surcharge",
				fieldtype="Check",
				insert_after="sb_forfettario_rivalsa",
				description="Rivalsa INPS Gestione Separata (art. 1, c. 212, L. 662/1996).",
			),
			dict(
				fieldname="rivalsa_cassa_type",
				label="Fund Type (TipoCassa)",
				fieldtype="Select",
				options="\n".join(c.CASSA_TYPES),
				insert_after="rivalsa_enabled",
				default=c.CASSA_INPS,
				depends_on=RIVALSA,
				mandatory_depends_on=RIVALSA,
			),
			dict(
				fieldname="rivalsa_rate",
				label="Surcharge Rate (%)",
				fieldtype="Percent",
				insert_after="rivalsa_cassa_type",
				default="4",
				depends_on=RIVALSA,
				mandatory_depends_on=RIVALSA,
			),
			dict(
				fieldname="rivalsa_account",
				label="Surcharge Account",
				fieldtype="Link",
				options="Account",
				insert_after="rivalsa_rate",
				depends_on=RIVALSA,
				mandatory_depends_on=RIVALSA,
			),
			# ----- Imposta di bollo -----
			dict(fieldname="cb_forfettario_bollo", fieldtype="Column Break", insert_after="rivalsa_account"),
			dict(
				fieldname="bollo_auto",
				label="Apply Stamp Duty Automatically",
				fieldtype="Check",
				insert_after="cb_forfettario_bollo",
				default="1",
				description="Imposta di bollo on invoices without VAT over the threshold (DPR 642/1972).",
			),
			dict(
				fieldname="bollo_threshold",
				label="Stamp Duty Threshold",
				fieldtype="Currency",
				insert_after="bollo_auto",
				default=str(c.BOLLO_THRESHOLD),
				depends_on=BOLLO,
			),
			dict(
				fieldname="bollo_amount",
				label="Stamp Duty Amount",
				fieldtype="Currency",
				insert_after="bollo_threshold",
				default=str(c.BOLLO_AMOUNT),
				depends_on=BOLLO,
			),
			dict(
				fieldname="bollo_charged_to_customer",
				label="Charge Stamp Duty to the Customer",
				fieldtype="Check",
				insert_after="bollo_amount",
				default="1",
				depends_on=BOLLO,
			),
			dict(
				fieldname="bollo_account",
				label="Stamp Duty Account",
				fieldtype="Link",
				options="Account",
				insert_after="bollo_charged_to_customer",
				depends_on=BOLLO,
				mandatory_depends_on=BOLLO,
			),
			dict(
				fieldname="forfettario_on_quotations",
				label="Apply Rivalsa and Stamp Duty on Quotations",
				fieldtype="Check",
				insert_after="bollo_account",
				default="1",
				depends_on=RF19,
				description="Quotations get the same rivalsa, 0% VAT and stamp duty rows as the invoices.",
			),
		],
		"Purchase Invoice": [historical_import_field("is_opening")],
		"Sales Invoice": [
			historical_import_field("is_opening"),
			# set by Import Sales Invoice: the invoice was issued outside ERPNext
			dict(
				fieldname="original_e_invoice",
				label="Imported E-Invoice",
				fieldtype="Data",
				insert_after="type_of_document",
				read_only=1,
				no_copy=1,
				print_hide=1,
				depends_on="original_e_invoice",
				description="Already issued outside ERPNext: the original XML is attached and no new one is created.",
			),
			dict(
				fieldname="original_e_invoice_total",
				label="Imported E-Invoice Total",
				fieldtype="Currency",
				insert_after="original_e_invoice",
				read_only=1,
				no_copy=1,
				print_hide=1,
				depends_on="original_e_invoice",
			),
			# written by erpnext_italy.sdi from the records of Fattura SDI
			dict(
				fieldname="sdi_status",
				label="SDI Status",
				fieldtype="Data",
				insert_after="original_e_invoice_total",
				read_only=1,
				no_copy=1,
				print_hide=1,
				allow_on_submit=1,
				in_standard_filter=1,
				depends_on="sdi_status",
			),
		],
	}


def make_custom_fields():
	create_custom_fields(get_custom_fields(), update=True)


def extend_natura_options():
	"""Add the Natura sub-codes to core's tax_exemption_reason.

	A property setter, not an edit of core's Custom Field: core's setup rewrites
	the field's options whenever it runs (new Italian company, migrate).
	"""
	options = "\n".join(["", *c.NATURA_CODES, *c.LEGACY_NATURA_CODES])
	for doctype in ("Sales Taxes and Charges", "Sales Invoice Item"):
		if frappe.get_meta(doctype).get_field("tax_exemption_reason"):
			make_property_setter(
				doctype,
				"tax_exemption_reason",
				"options",
				options,
				"Text",
				validate_fields_for_doctype=False,
			)


def label_payment_code():
	"""Core's field is labelled just "Code", at the end of the form: say what it is for."""
	for doctype in ("Mode of Payment", "Payment Schedule"):
		if frappe.get_meta(doctype).get_field("mode_of_payment_code"):
			for prop, value, kind in (
				("label", "E-Invoice Payment Code", "Data"),
				("description", "ModalitaPagamento of the e-invoice (MP01-MP23).", "Text"),
			):
				make_property_setter(
					doctype, "mode_of_payment_code", prop, value, kind, validate_fields_for_doctype=False
				)
	make_property_setter(
		"Mode of Payment", "mode_of_payment_code", "in_list_view", "1", "Check", validate_fields_for_doctype=False
	)


def setup():
	from erpnext_italy.payment import set_standard_codes

	make_custom_fields()
	extend_natura_options()
	if frappe.db.exists("Company", {"country": "Italy"}):
		label_payment_code()
		set_standard_codes()

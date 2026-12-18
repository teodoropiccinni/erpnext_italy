"""Italian charts of accounts for a company.

- it_cee: CEE chart (artt. 2424-2425 c.c.), every legal form and regime.
- it_ebridge: mastro / conto / sottoconto numbering (e.g. 29/15/54) of the eBridge
  (Buffetti) accounting used by many commercialisti; società di capitali, ordinary VAT.

ERPNext loads chart templates only from its own folder, so the template lives
in erpnext_italy/charts and is applied with apply_chart: the same steps as the
Chart of Accounts Importer (refused once the company has ledger entries), plus
the account links the importer does not clear, and explicit company defaults
from the template's "company_defaults" (account numbers), instead of ERPNext's
lookup by translated account names.

The code of this app finds accounts by their CEE number (constants.py: VAT,
ritenute, IRES/IRAP advances). A chart with other numbers lists the same roles in
its "number_map", and Company.italian_chart records which chart the company uses,
so account_by_number() keeps working for both.
"""

import json
import os

import frappe
from frappe import _

from erpnext_italy import constants as c
from erpnext_italy.forfettario import is_forfettario

CHARTS = {"it_cee": "it_cee.json", "it_ebridge": "it_ebridge.json"}
DEFAULT_CHART = "it_cee"

_cache: dict[str, dict] = {}


def load_chart(chart: str = DEFAULT_CHART) -> dict:
	if chart not in CHARTS:
		frappe.throw(_("Unknown chart {0}").format(chart))
	if chart not in _cache:
		path = os.path.join(os.path.dirname(__file__), "charts", CHARTS[chart])
		with open(path) as f:
			_cache[chart] = json.load(f)
	return _cache[chart]


def chart_allowed(template: dict, fiscal_regime: str | None) -> bool:
	from erpnext_italy.forfettario import code

	return code(fiscal_regime) not in (template.get("regimes_not") or [])


@frappe.whitelist()
def list_charts(company: str | None = None) -> list[dict]:
	"""Charts that can be applied, with the one the company uses now."""
	fiscal_regime = current = None
	if company:
		frappe.has_permission("Company", "read", company, throw=True)
		fiscal_regime, current = frappe.db.get_value("Company", company, ["fiscal_regime", "italian_chart"])
	out = []
	for chart in CHARTS:
		template = load_chart(chart)
		out.append(
			dict(
				chart=chart,
				title=template["name"],
				description=template.get("description") or "",
				allowed=chart_allowed(template, fiscal_regime),
				current=chart == current,
			)
		)
	return out


def iter_accounts(tree: dict, parent_number: str | None = None):
	"""Yield (account_name, number, node, is_group) for every account in a chart tree."""
	meta_keys = {"account_number", "account_type", "root_type", "is_group", "tax_rate", "account_currency"}
	for name, node in tree.items():
		if name in meta_keys or not isinstance(node, dict):
			continue
		children = {k: v for k, v in node.items() if k not in meta_keys and isinstance(v, dict)}
		yield name, str(node.get("account_number") or ""), node, bool(children or node.get("is_group"))
		yield from iter_accounts(children)


def variant_applies(variant: dict, fiscal_regime: str | None, legal_form: str | None) -> bool:
	"""A variant's "when": {"fiscal_regime_not": [codes]} and/or {"legal_form": [codes]}."""
	from erpnext_italy.forfettario import code

	when = variant.get("when") or {}
	if "fiscal_regime_not" in when and code(fiscal_regime) in when["fiscal_regime_not"]:
		return False
	if "legal_form" in when and code(legal_form) not in when["legal_form"]:
		return False
	return True


def _find(tree: dict, number: str):
	"""(parent dict, name, node) of the account with this number, or None."""
	for name, node in tree.items():
		if not isinstance(node, dict):
			continue
		if str(node.get("account_number") or "") == number:
			return tree, name, node
		found = _find(node, number)
		if found:
			return found
	return None


def build_tree(template: dict, fiscal_regime: str | None = None, legal_form: str | None = None) -> dict:
	"""The template's tree with the variants for this regime and legal form applied.

	A variant removes accounts by number, then adds accounts under a parent number.
	"""
	import copy

	tree = copy.deepcopy(template["tree"])
	for variant in template.get("variants") or []:
		if not variant_applies(variant, fiscal_regime, legal_form):
			continue
		for number in variant.get("remove") or []:
			found = _find(tree, number)
			if found:
				parent, name, _node = found
				del parent[name]
		for parent_number, accounts in (variant.get("add") or {}).items():
			found = _find(tree, parent_number)
			if not found:
				frappe.throw(_("Chart variant {0}: no account {1}").format(variant["name"], parent_number))
			found[2].update(copy.deepcopy(accounts))
	return tree


def transactions_exist(company: str) -> list[str]:
	"""Doctypes that hold this company's accounting data (drafts included)."""
	found = []
	for doctype in ("GL Entry", "Payment Ledger Entry", "Stock Ledger Entry"):
		if frappe.db.exists(doctype, {"company": company}):
			found.append(doctype)
	for doctype in (
		"Sales Invoice",
		"Purchase Invoice",
		"Journal Entry",
		"Payment Entry",
		"POS Invoice",
		"Expense Claim",
		"Asset",
		"Period Closing Voucher",
	):
		if frappe.db.table_exists(doctype) and frappe.db.exists(
			doctype, {"company": company, "docstatus": ("<", 2)}
		):
			found.append(doctype)
	return found


@frappe.whitelist()
def get_chart_status(company: str) -> dict:
	frappe.has_permission("Company", "read", company, throw=True)
	return {"blocking": transactions_exist(company), "accounts": frappe.db.count("Account", {"company": company})}


@frappe.whitelist()
def apply_chart(company: str, chart: str = DEFAULT_CHART) -> int:
	"""Replace the company's chart of accounts with an Italian template."""
	frappe.only_for(("System Manager", "Accounts Manager"))
	frappe.has_permission("Company", "write", company, throw=True)

	template = load_chart(chart)
	validate_company(company)
	fiscal_regime, legal_form = frappe.db.get_value("Company", company, ["fiscal_regime", "legal_form"])
	if not chart_allowed(template, fiscal_regime):
		frappe.throw(
			_("The chart {0} is not meant for the fiscal regime {1}.").format(template["name"], fiscal_regime)
		)
	tree = build_tree(template, fiscal_regime, legal_form)

	clear_account_links(company)

	from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import create_charts
	from erpnext.accounts.doctype.chart_of_accounts_importer.chart_of_accounts_importer import (
		unset_existing_data,
	)

	unset_existing_data(company)
	frappe.local.flags.ignore_root_company_validation = True
	create_charts(company, custom_chart=tree)
	frappe.db.set_value("Company", company, "italian_chart", chart)

	set_company_defaults(company, template)
	if not is_forfettario(fiscal_regime):
		from erpnext_italy.ritenuta import create_withholding_category
		from erpnext_italy.vat import create_vat_templates

		create_vat_templates(company)
		create_withholding_category(company)
	return frappe.db.count("Account", {"company": company})


def validate_company(company: str):
	parent, allow_child = frappe.get_cached_value(
		"Company", company, ["parent_company", "allow_account_creation_against_child_company"]
	)
	if parent and not allow_child:
		frappe.throw(_("{0} is a child company: apply the chart to its parent company.").format(company))

	blocking = transactions_exist(company)
	if blocking:
		frappe.throw(
			_(
				"Company {0} already has accounting documents ({1}). The chart of accounts can only be "
				"replaced before the first transaction; cancel and delete them first."
			).format(company, ", ".join(_(d) for d in blocking)),
			title=_("Chart of Accounts"),
		)


def clear_account_links(company: str):
	"""Remove what links to the old accounts and that unset_existing_data keeps."""
	for name in frappe.get_all("Item Tax Template", filters={"company": company}, pluck="name"):
		frappe.delete_doc("Item Tax Template", name, ignore_permissions=True)

	# child rows keyed by company (Item / Item Group defaults, HRMS expense claim
	# types and salary components, asset categories)
	for doctype in (
		"Item Default",
		"Expense Claim Account",
		"Salary Component Account",
		"Asset Category Account",
	):
		if not frappe.db.table_exists(doctype):
			continue
		meta = frappe.get_meta(doctype)
		column = next((f for f in ("company", "company_name") if meta.has_field(f)), None)
		if column:
			frappe.db.delete(doctype, {column: company})

	if frappe.db.table_exists("Warehouse"):
		frappe.db.set_value("Warehouse", {"company": company}, "account", None, update_modified=False)

	# custom fields: core's unset_existing_data clears only the standard ones
	if roles := [r for r in c.ROLE_ACCOUNTS if frappe.get_meta("Company").has_field(r)]:
		frappe.db.set_value("Company", company, dict.fromkeys(roles), update_modified=False)


def chart_number(company: str, number: str) -> str:
	"""The company's own number for a CEE account number (see number_map)."""
	chart = frappe.get_cached_value("Company", company, "italian_chart") if frappe.db.has_column(
		"Company", "italian_chart"
	) else None
	if not chart or chart not in CHARTS:
		return number
	return (load_chart(chart).get("number_map") or {}).get(number, number)


def account_by_number(company: str, number: str) -> str | None:
	return frappe.db.get_value(
		"Account", {"company": company, "account_number": chart_number(company, number), "is_group": 0}, "name"
	)


def role_account(company: str, role: str) -> str | None:
	"""The account of a tax role (a field of c.ROLE_ACCOUNTS): the Company's, else the CEE one."""
	return frappe.get_cached_value("Company", company, role) or account_by_number(
		company, c.ROLE_ACCOUNTS[role]
	)


def role_label(role: str) -> str:
	return _(frappe.get_meta("Company").get_label(role))


def missing_roles_error(company: str, roles) -> str:
	return _(
		"Company {0} has no {1}: set it in the section Italian Tax Accounts of the Company, "
		"or apply the Italian CEE chart of accounts."
	).format(company, ", ".join(role_label(r) for r in roles))


def role_account_errors(company: str, values: dict) -> list[str]:
	"""values: role -> (account, its company, is_group) for the roles that are set."""
	errors = []
	for role, (account, owner, is_group) in values.items():
		if owner != company:
			errors.append(_("{0}: account {1} belongs to company {2}.").format(role_label(role), account, owner))
		elif is_group:
			errors.append(_("{0}: account {1} is a group.").format(role_label(role), account))

	seen = {}
	for role in c.VAT_ROLES:
		account = values.get(role, (None,))[0]
		if account and account in seen:
			errors.append(
				_("{0} and {1} need two different accounts.").format(role_label(seen[account]), role_label(role))
			)
		seen.setdefault(account, role)
	return errors


def validate_role_accounts(doc, method=None):
	"""Company validate: the accounts of the tax roles belong to the company, one per VAT role."""
	values = {}
	for role in c.ROLE_ACCOUNTS:
		if account := doc.get(role):
			owner, is_group = frappe.db.get_value("Account", account, ["company", "is_group"]) or (None, 0)
			values[role] = (account, owner, is_group)
	if errors := role_account_errors(doc.name, values):
		frappe.throw("<br>".join(errors), title=_("Italian Tax Accounts"))


def set_company_defaults(company: str, template: dict):
	doc = frappe.get_doc("Company", company)
	meta = doc.meta
	values = {}
	for fieldname, number in (template.get("company_defaults") or {}).items():
		if meta.get_field(fieldname):
			values[fieldname] = account_by_number(company, number)

	from erpnext_italy.forfettario import is_forfettario

	if is_forfettario(doc.get("fiscal_regime")):
		for fieldname, number in (template.get("forfettario_defaults") or {}).items():
			if meta.get_field(fieldname):
				values[fieldname] = account_by_number(company, number)
	else:
		# shown on the Company, so it is clear which accounts the reports and templates use
		for fieldname, number in c.ROLE_ACCOUNTS.items():
			if meta.get_field(fieldname):
				values[fieldname] = account_by_number(company, number)

	doc.update(values)
	doc.flags.ignore_mandatory = True
	doc.save()

	if doc.default_cash_account:
		doc.set_mode_of_payment_account()

	if is_forfettario(doc.get("fiscal_regime")) and doc.get("forfettario_vat_account"):
		from erpnext_italy.forfettario import create_tax_template

		create_tax_template(company)

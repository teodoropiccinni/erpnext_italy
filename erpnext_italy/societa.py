"""Società di capitali (SRL, SRLS, SPA, ...): Company checks.

- share capital within the legal limits: SRLS 1 - 9,999.99 (art. 2463-bis c.c.),
  SRL at least 1 (art. 2463 c.c.), SPA/SAPA at least 50,000 (art. 2327 c.c.);
- not in the forfettario (only natural persons, checked in forfettario.py);
- REA data (office, number, share capital, sole member, liquidation state) must be
  on invoices and letters (art. 2250 c.c.) and goes in <IscrizioneREA> of the
  e-invoice: warn while it is incomplete; the liquidation state defaults to LN;
- sole member (Socio unico) only exists for a società di capitali: warn when another
  legal form has it, because it would print on documents and go in <SocioUnico>.
"""

import frappe
from frappe import _
from frappe.utils import flt

from erpnext_italy import constants as c
from erpnext_italy.forfettario import code

NOT_IN_LIQUIDATION = "LN-Non in Liquidazione"


def is_capital_company(legal_form: str | None) -> bool:
	return code(legal_form) in c.CAPITAL_LEGAL_FORMS


def capital_error(legal_form: str | None, capital: float) -> str | None:
	"""Why the share capital is not allowed for this legal form (None if fine or unset)."""
	form, capital = code(legal_form), flt(capital, 2)
	if not capital:
		return None
	if form == "SRLS" and not (c.SRL_MIN_CAPITAL <= capital <= c.SRLS_MAX_CAPITAL):
		return _("The share capital of an SRLS must be between {0} and {1}.").format(
			c.SRL_MIN_CAPITAL, c.SRLS_MAX_CAPITAL
		)
	if form == "SRL" and capital < c.SRL_MIN_CAPITAL:
		return _("The share capital of an SRL must be at least {0}.").format(c.SRL_MIN_CAPITAL)
	if form in ("SPA", "SAPA") and capital < c.SPA_MIN_CAPITAL:
		return _("The share capital of an SPA or SAPA must be at least {0}.").format(c.SPA_MIN_CAPITAL)
	return None


def sole_member_warning(legal_form: str | None, no_of_members: str | None) -> str | None:
	"""Why No. of Members should be cleared for this legal form (None if fine)."""
	if not legal_form or not no_of_members or is_capital_company(legal_form):
		return None
	return _(
		"No of Members is set to {0}, but a {1} is not a società di capitali: Socio unico "
		"applies only to SRL, SPA and the other capital companies. Clear the field, otherwise "
		"it prints on documents and goes in the e-invoice."
	).format(no_of_members, code(legal_form))


def validate_company(doc, method=None):
	warning = sole_member_warning(doc.get("legal_form"), doc.get("no_of_members"))
	if warning:
		frappe.msgprint(warning, indicator="orange", title=_("Socio unico"))

	if not is_capital_company(doc.get("legal_form")):
		return

	error = capital_error(doc.legal_form, doc.get("share_capital_amount"))
	if error:
		frappe.throw(error, title=_("Share Capital"))

	if not doc.get("liquidation_state"):
		doc.liquidation_state = NOT_IN_LIQUIDATION

	missing = [
		doc.meta.get_label(field)
		for field in ("registration_number", "registrar_office_province", "share_capital_amount", "no_of_members")
		if not doc.get(field)
	]
	if missing and doc.get("country") == "Italy":
		frappe.msgprint(
			_(
				"Fill in {0}: a {1} must show its REA registration on invoices (art. 2250 c.c.) "
				"and the e-invoice carries it in IscrizioneREA."
			).format(", ".join(missing), code(doc.legal_form)),
			indicator="orange",
			title=_("REA Data"),
		)

"""Intermediary behind an SDI recipient code (codice destinatario).

There is no official public list. codici_sdi.json was put together on 14/12/2026 from eight
published lists and keeps the codes named by at least two that do not copy each other.
`disputed`: the lists give different names. A code that is not there may still be valid.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

import frappe
from frappe import _
from frappe.utils import cstr

from erpnext_italy.intermediari import IntermediariFatturaPA

NO_CODE = "0000000"  # the invoices arrive by PEC or in the tax portal


@lru_cache(maxsize=None)
def known_codes() -> dict[str, dict]:
	rows = json.loads((Path(__file__).parent / "codici_sdi.json").read_text(encoding="utf-8"))
	return {row["code"]: row for row in rows}


def identify(code: str) -> dict | None:
	"""{code, name, disputed, provider}; provider: option of Intermediario FatturaPA, if integrated."""
	row = known_codes().get(cstr(code).strip().upper())
	if not row:
		return None
	provider = next(
		(name for name, cls in IntermediariFatturaPA.providers().items() if row["code"] in cls.recipient_codes), None
	)
	return dict(code=row["code"], name=row["name"], disputed=bool(row.get("disputed")), provider=provider)


@frappe.whitelist()
def get_intermediaries() -> list[dict]:
	"""The whole list, integrated ones first."""
	return sorted((identify(code) for code in known_codes()), key=lambda r: (not r["provider"], r["name"].casefold()))


def validate_company(doc, method=None):
	code = cstr(doc.get("sdi_recipient_code")).strip().upper()
	if code and not re.fullmatch(r"[A-Z0-9]{7}", code):
		frappe.throw(_("The SDI recipient code has 7 letters or digits: {0}.").format(code))
	if doc.get("sdi_recipient_code") != code:
		doc.sdi_recipient_code = code or None

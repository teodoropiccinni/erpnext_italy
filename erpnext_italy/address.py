"""Italian province names that core's list (erpnext.regional.italy.state_codes) misses.

Core knows some provinces only by their English or double name ("Turin", "Livorno or
Leghorn"), so an Address with state "Torino" gets no State Code and the e-invoice has
no <Provincia>.
"""

from frappe.utils import cstr

ITALY_NAMES = ("Italy", "Italia", "Italian Republic", "Repubblica Italiana")

PROVINCES = {
	"benevento": "BN",
	"bolzano": "BZ",
	"forlì-cesena": "FC",
	"genova": "GE",
	"livorno": "LI",
	"mantova": "MN",
	"monza e brianza": "MB",
	"monza e della brianza": "MB",
	"padova": "PD",
	"pesaro-urbino": "PU",
	"reggio di calabria": "RC",
	"reggio nell'emilia": "RE",
	"sud sardegna": "SU",
	"torino": "TO",
}


def province_code(state) -> str | None:
	return PROVINCES.get(cstr(state).strip().lower().replace("’", "'"))


def set_state_code(doc, method=None):
	"""Runs after core's set_state_code, only for the names core does not know."""
	if doc.get("country") not in ITALY_NAMES or not doc.meta.has_field("state_code"):
		return
	if province := province_code(doc.get("state")):
		doc.state_code = province

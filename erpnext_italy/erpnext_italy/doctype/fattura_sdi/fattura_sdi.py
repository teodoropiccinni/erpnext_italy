from frappe.model.document import Document


class FatturaSDI(Document):
	"""Log of an invoice sent to, or received from, SDI. Written only by erpnext_italy.sdi."""

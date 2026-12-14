"""Arxivar IX-FE (Able Tech), Invoice API v3.1.

https://ixapi.arxivar.it/Invoice/swagger/index.html - the v1 of the API is deprecated.
Every path needs the AOO (UUID) and the UO (5 characters) of the account. Notifications
come from a queue: they are read, saved, then acknowledged (`confirm`).

Not documented in the swagger, to confirm with a real account: the `Bearer ` prefix of
X-Authorization, and whether a new subscription starts from the past notifications.
"""

import base64

from frappe import _
from frappe.utils import cstr

from erpnext_italy import intermediari as i
from erpnext_italy.intermediari import Aggiornamento, EsitoIncerto, FileFattura

STATUSES = {
	"VALIDATION_ERROR": i.PROCESSING_ERROR,
	"SIGN_ERROR": i.PROCESSING_ERROR,
	"SDI_DELIVERED": i.SENT,
	"DELIVERY_RECEIPT_B2B": i.DELIVERED,
	"FAILED_DELIVERY_B2B": i.NOT_DELIVERED,
	"REJECTION_B2B": i.REJECTED,
	"DELIVERY_RECEIPT_PA": i.DELIVERED,
	"FAILED_DELIVERY_PA": i.NOT_DELIVERED,
	"REJECTION_PA": i.REJECTED,
	"DEADLINE_PASSED_PA": i.DEADLINE_PASSED,
	"PROOF_OF_TRANSMISSION_PA": i.UNDELIVERABLE,
}
PAGE_SIZE = 50


def errors_text(notification: dict) -> str | None:
	"""Codes and descriptions of a rejection, or the message of the notification."""
	blocks = [notification.get("validationError")]
	for key in ("b2bNotifications", "paNotifications"):
		group = notification.get(key) or {}
		blocks += [group.get("rejection"), group.get("outcome")]
	lines = []
	for block in filter(None, blocks):
		lines += [f"{e.get('code')}: {e.get('description')}" for e in block.get("errors") or []]
		lines += [cstr(block[key]) for key in ("note", "motivation") if block.get(key)]
	return "\n".join(lines) or notification.get("message")


def status_of(notification: dict) -> str | None:
	kind = notification.get("notificationType")
	if kind == "OUTCOME_PA":
		outcome = cstr(((notification.get("paNotifications") or {}).get("outcome") or {}).get("type"))
		return i.ACCEPTED if outcome.upper() == "ACCEPTED" else i.REFUSED
	return STATUSES.get(kind)


class Arxivar(i.IntermediariFatturaPA):
	name = "Arxivar IX-FE"
	schema_name = "arxivar"
	recipient_codes = ("A4707H7",)
	uses_queue = True

	def __init__(self, settings):
		super().__init__(settings)
		self._acks: list[tuple[str, dict]] = []

	@property
	def _unit(self):
		return dict(aooUID=self.settings.aoo_uid, uoUID=self.settings.uo_uid)

	def request_token(self):
		data = self.call(
			"Token",
			body=dict(
				grant_type="password",
				username=self.settings.username,
				password=self.settings.get_password("password"),
			),
			signed_in=False,
		)
		return data["access_token"], data["expires_in"]

	def auth_headers(self, token):
		return {"X-Authorization": f"Bearer {token}"}

	def test(self):
		last = self.call("TransmissionUploadInvoiceLast", path=self._unit)
		return _("Signed in. Invoices in the last uploads: {0}.").format(len(last or []))

	def send(self, file_name, xml, external_id):
		data = self.call(
			"TransmissionUploadInvoice",
			path=self._unit,
			body=dict(
				invoiceFile=dict(name=file_name, buffer=base64.b64encode(xml).decode()), externalId=external_id
			),
		)
		if not data.get("invoiceUID"):
			raise EsitoIncerto(_("Arxivar gave no identifier for the invoice."))
		return Aggiornamento(i.TAKEN_OVER, provider_id=data["invoiceUID"], file_name=file_name)

	def find_sent(self, record):
		data = self.call(
			"TransmissionUploadInvoiceCheckLast", path=self._unit, query=dict(externalID=record.name)
		)
		if not data.get("invoiceUID"):
			return None
		return Aggiornamento(i.TAKEN_OVER, provider_id=data["invoiceUID"], file_name=data.get("fileName"))

	def updates(self, records):
		by_id = {r.provider_id: r.name for r in records if r.provider_id}
		by_external = {r.name: r.name for r in records}
		out = {}
		for row in self._notifications("Transmission", "transmission_subscription"):
			name = by_id.get(row.get("invoiceUID")) or by_external.get(row.get("externalId"))
			status = status_of(row)
			if name and status:
				out[name] = Aggiornamento(
					status,
					provider_id=row.get("invoiceUID"),
					sdi_id=row.get("exchangeSystemUID"),
					message=errors_text(row),
				)
		return out

	def received(self, since, known):
		for row in self._notifications("Reception", "reception_subscription"):
			uid = row.get("invoiceUID")
			if row.get("notificationType") != "TAKEN_OVER" or known(None, uid, row.get("exchangeSystemUID")):
				continue
			content = self.call("GetReceptionInvoiceFileUnwrapped", path=dict(self._unit, invoiceUID=uid), raw=True)
			yield FileFattura(f"{uid}.xml", content, provider_id=uid, sdi_id=row.get("exchangeSystemUID"))

	def confirm(self):
		more = bool(self._acks)
		while self._acks:
			operation, path = self._acks[0]
			self.call(operation, path=path)
			self._acks.pop(0)
		return more

	# ----------

	def _notifications(self, side: str, field: str):
		"""Read the queue. The next page comes only after the acknowledgement of this one,
		so one page is read for each run and confirmed when its content has been saved."""
		subscription = self.settings.get(field)
		if not subscription:
			data = self.call(f"{side}Subscribe", path=self._unit, body={})
			subscription = data["subscriptionUID"]
			self.settings.db_set(field, subscription, update_modified=False, commit=True)
		path = dict(self._unit, subscriptionUID=subscription)
		data = self.call(f"Get{side}Notifications", path=path, query=dict(take=PAGE_SIZE))
		if data.get("ackUID"):
			self._acks.append((f"{side}SubscriptionAck", dict(path, ackUID=data["ackUID"])))
		return data.get("notifications") or []

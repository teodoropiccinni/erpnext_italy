"""Aruba Fatturazione Elettronica (Aruba PEC S.p.A.).

https://fatturazioneelettronica.aruba.it/apidoc/docs.html - API for Premium accounts, or
basic ones that delegated a Premium account. Aruba signs the files and names them.
"""

import base64

from frappe import _
from frappe.utils import add_days, cstr, get_datetime, getdate

from erpnext_italy import intermediari as i
from erpnext_italy.einvoice import strip_country
from erpnext_italy.intermediari import Aggiornamento, EsitoIncerto, FileFattura, IntermediarioError

STATUSES = {
	"presa in carico": i.TAKEN_OVER,
	"errore elaborazione": i.PROCESSING_ERROR,
	"inviata": i.SENT,
	"scartata": i.REJECTED,
	"non consegnata": i.NOT_DELIVERED,
	"recapito impossibile": i.UNDELIVERABLE,
	"consegnata": i.DELIVERED,
	"accettata": i.ACCEPTED,
	"rifiutata": i.REFUSED,
	"decorrenza termini": i.DEADLINE_PASSED,
}
OK = ("0000", "", None)
# generic error, error while saving, file already sent: it may be in their system
UNCLEAR = ("0001", "0013", "0034")
# the web services are for Premium accounts and the Base accounts that delegated one:
# a Base account alone signs in, then every invoice call answers 0093
NO_DELEGATION = "0093"
PAGE_SIZE = 100


def error_text(code, text):
	if code == NO_DELEGATION:
		return _(
			"Aruba {0}: this account cannot use the Aruba web services. They work for Premium accounts and "
			"for Base accounts that delegated a Premium one: upgrade to Premium or add the delegation in "
			"the Aruba panel. Meanwhile, download the invoices from the Aruba panel and load them with "
			"Import Sales Invoice / Import Supplier Invoice."
		).format(code)
	return f"Aruba {code}: {text}"


class Aruba(i.IntermediariFatturaPA):
	name = "Aruba"
	schema_name = "aruba"
	recipient_codes = ("KRRH6B9",)
	lists_sent = True
	transmitter = "01879020517"  # Aruba PEC S.p.A., checked on upload (error 0094)

	def request_token(self):
		data = self.call(
			"signin",
			form=dict(
				grant_type="password",
				username=self.settings.username,
				password=self.settings.get_password("password"),
			),
			signed_in=False,
		)
		return data["access_token"], data.get("expires_in") or 1800

	def auth_headers(self, token):
		return {"Authorization": f"Bearer {token}"}

	def test(self):
		data = self.call("userInfo")
		status = data.get("accountStatus") or {}
		if status.get("expired"):
			raise IntermediarioError(_("The Aruba account has expired or is suspended."))
		# signing in is not enough: the invoice calls also need a Premium account or its delegation
		self._check(self.call("findSent", query=self._query("findSent", 1, 1, None)))
		return _("Signed in as {0} ({1}), valid until {2}.").format(
			data.get("userDescription") or "", data.get("vatCode") or "", status.get("expirationDate") or "-"
		)

	def send(self, file_name, xml, external_id):
		data = self.call("uploadInvoice", body=dict(dataFile=base64.b64encode(xml).decode()))
		code, text = data.get("errorCode"), cstr(data.get("errorDescription"))
		if code not in OK:
			raise (EsitoIncerto if code in UNCLEAR else IntermediarioError)(error_text(code, text))
		if not data.get("uploadFileName"):
			raise EsitoIncerto(_("Aruba gave no file name. {0}").format(text))
		return Aggiornamento(i.TAKEN_OVER, file_name=data["uploadFileName"], message=text)

	def updates(self, records):
		out = {}
		for record in records:
			if record.provider_file_name:
				try:
					data = self.call(
						"getSentByFilename", query=dict(filename=record.provider_file_name, includeFile="false")
					)
					self._check(data)
					out[record.name] = self._status(data)
				except IntermediarioError as e:
					# one invoice must not stop the others
					out[record.name] = Aggiornamento(record.status, message=str(e))
		return out

	def find_sent(self, record):
		for row in self._list("findSent", add_days(getdate(record.sent_on), -1)):
			if any(cstr(x.get("number")) == record.invoice_number for x in row.get("invoices") or []):
				return self._status(row)
		return None

	def received(self, since, known):
		for row in self._list("findReceived", since):
			if known(row["filename"], cstr(row.get("id")), cstr(row.get("idSdi"))):
				continue
			data = self.call("getReceivedUnsigned", query=dict(filename=row["filename"]))
			self._check(data)
			yield self._file(row, data.get("unsignedFile"), i.RECEIVED)

	def sent(self, since, known):
		for row in self._list("findSent", since):
			if known(row["filename"], cstr(row.get("id")), cstr(row.get("idSdi"))):
				continue
			data = self.call("getSentByFilename", query=dict(filename=row["filename"]))
			self._check(data)
			yield self._file(row, data.get("file"), self._status(data).status)

	# ----------

	def _check(self, data):
		if data.get("errorCode") not in OK:
			raise IntermediarioError(error_text(data["errorCode"], cstr(data.get("errorDescription"))))

	def _query(self, operation, page, size, since):
		side = "Sender" if operation == "findSent" else "Receiver"
		return {
			"username": self.settings.username,
			"page": page,
			"size": size,
			"startDate": get_datetime(since).strftime("%Y-%m-%dT%H:%M:%S.000Z") if since else None,
			# mandatory for Premium accounts
			f"country{side}": "IT",
			f"vatcode{side}": strip_country(self.settings.tax_id, "IT"),
		}

	def _list(self, operation, since):
		page = 1
		while True:
			data = self.call(operation, query=self._query(operation, page, PAGE_SIZE, since))
			self._check(data)
			yield from data.get("content") or []
			if data.get("last", True) or not data.get("content"):
				return
			page += 1

	def _file(self, row, content, status):
		return FileFattura(
			file_name=row["filename"],
			content=base64.b64decode(content or ""),
			provider_id=cstr(row.get("id")),
			sdi_id=cstr(row.get("idSdi")),
			status=status,
		)

	def _status(self, data):
		rows = data.get("invoices") or [{}]
		text = cstr(rows[0].get("status"))
		return Aggiornamento(
			STATUSES.get(text.strip().lower(), i.TAKEN_OVER),
			provider_id=cstr(data.get("id")) or None,
			file_name=data.get("filename"),
			sdi_id=cstr(data.get("idSdi")) or None,
			message=rows[0].get("statusDescription") or (None if text.strip().lower() in STATUSES else text),
		)

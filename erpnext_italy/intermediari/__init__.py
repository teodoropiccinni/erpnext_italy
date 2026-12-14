"""Intermediaries that send e-invoices to SDI and receive them for a company.

`IntermediariFatturaPA` is the abstract class. A provider is a subclass plus its API
description in schemas/<name>.json (OpenAPI). The description gives hosts, paths, required
parameters and limits, so the subclass only says which operation does what.
"""

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import frappe
import requests
from frappe import _
from frappe.utils import cint, cstr

SCHEMAS = Path(__file__).parent / "schemas"
TIMEOUT = (10, 60)
METHODS = ("get", "post", "put", "delete")

# status of an e-invoice, the same for every provider
SENDING = "Sending"
TO_VERIFY = "To Verify"  # no clear answer: it may have been sent
TAKEN_OVER = "Taken Over"
PROCESSING_ERROR = "Processing Error"  # refused by the provider, never reached SDI
SENT = "Sent to SDI"
REJECTED = "Rejected by SDI"  # not issued: correct it and send it again
NOT_DELIVERED = "Not Delivered"  # issued: the customer finds it in the tax portal
UNDELIVERABLE = "Undeliverable"
DELIVERED = "Delivered"
ACCEPTED = "Accepted"
REFUSED = "Refused by Customer"
DEADLINE_PASSED = "Deadline Passed"
RECEIVED = "Received"

# the invoice does not exist for the tax authority: it can be sent again
NOT_ISSUED = (PROCESSING_ERROR, REJECTED)


class IntermediarioError(frappe.ValidationError):
	"""The provider refused the request: nothing was sent."""


class EsitoIncerto(IntermediarioError):
	"""No answer, or an unclear one: the invoice may have been sent."""


@dataclass
class Aggiornamento:
	"""News about a sent invoice."""

	status: str
	provider_id: str | None = None
	file_name: str | None = None
	sdi_id: str | None = None
	message: str | None = None


@dataclass
class FileFattura:
	"""An invoice file downloaded from the provider."""

	file_name: str
	content: bytes
	provider_id: str | None = None
	sdi_id: str | None = None
	status: str = RECEIVED


@lru_cache(maxsize=None)
def load_schema(name: str) -> dict:
	return json.loads((SCHEMAS / f"{name}.json").read_text(encoding="utf-8"))


class IntermediariFatturaPA(ABC):
	@property
	@abstractmethod
	def name(self) -> str:
		"""Option of the field Provider."""

	@property
	@abstractmethod
	def schema_name(self) -> str:
		"""File in schemas/, without .json."""

	# IdTrasmittente the provider asks for; None: the company's fiscal code
	transmitter: str | None = None
	# SDI recipient codes of the provider
	recipient_codes: tuple[str, ...] = ()
	# `updates` empties a queue: it needs all the open records, not one
	uses_queue = False
	# `sent` works: the invoices sent outside ERPNext can be downloaded
	lists_sent = False

	def __init__(self, settings):
		self.settings = settings
		self.schema = load_schema(self.schema_name)
		self.operations = {
			operation["operationId"]: (method, path, operation)
			for path, methods in self.schema["paths"].items()
			for method, operation in methods.items()
			if method in METHODS
		}
		self._last_call: dict[str, float] = {}

	@staticmethod
	def providers() -> dict[str, type["IntermediariFatturaPA"]]:
		from erpnext_italy.intermediari import aruba, arxivar  # noqa: F401 (registers the subclasses)

		return {cls.name: cls for cls in IntermediariFatturaPA.__subclasses__()}

	@staticmethod
	def for_settings(settings) -> "IntermediariFatturaPA":
		cls = IntermediariFatturaPA.providers().get(settings.provider)
		if not cls:
			frappe.throw(_("Unknown e-invoice provider: {0}.").format(settings.provider))
		return cls(settings)

	# ---------- what a provider must do ----------

	@abstractmethod
	def request_token(self) -> tuple[str, int]:
		"""Sign in. Returns the token and the seconds it lasts."""

	@abstractmethod
	def auth_headers(self, token: str) -> dict:
		...

	@abstractmethod
	def test(self) -> str:
		"""A read-only call with the credentials. Returns a line for the user."""

	@abstractmethod
	def send(self, file_name: str, xml: bytes, external_id: str) -> Aggiornamento:
		...

	@abstractmethod
	def updates(self, records: list) -> dict[str, Aggiornamento]:
		"""Status of the given outgoing records, by record name. Missing: no news."""

	@abstractmethod
	def find_sent(self, record) -> Aggiornamento | None:
		"""Look for an invoice whose sending had no clear answer."""

	@abstractmethod
	def received(self, since, known) -> "list[FileFattura]":
		"""Yield the received invoices. `known(file_name, provider_id, sdi_id)` tells which to skip."""

	def confirm(self) -> bool:
		"""After what `updates` / `received` gave has been saved. True: there may be more."""
		return False

	def sent(self, since, known) -> "list[FileFattura]":
		"""Yield the invoices sent outside ERPNext."""
		frappe.throw(_("{0}: the download of sent invoices is not available.").format(self.name))

	# ---------- HTTP ----------

	@property
	def _cache_key(self) -> str:
		return f"sdi_token:{self.settings.name}:{self.name}:{self.settings.environment}:{self.settings.username}"

	def clear_token(self):
		frappe.cache.delete_value(self._cache_key)

	def token(self) -> str:
		if token := frappe.cache.get_value(self._cache_key, expires=True):
			return token
		wait_key = f"{self._cache_key}:wait"
		if frappe.cache.get_value(wait_key, expires=True):
			raise IntermediarioError(_("{0} allows one sign-in per minute: try again shortly.").format(self.name))
		if interval := cint(self.schema.get("x-sign-in-interval")):
			frappe.cache.set_value(wait_key, 1, expires_in_sec=interval)
		token, seconds = self.request_token()
		frappe.cache.set_value(self._cache_key, token, expires_in_sec=max(cint(seconds) - 120, 60))
		return token

	def build(self, operation_id: str, path=None, query=None, body=None) -> tuple[str, str, dict]:
		"""(method, URL, query) of an operation, after checking them against the schema."""
		method, template, operation = self.operations[operation_id]
		path, query = path or {}, {k: v for k, v in (query or {}).items() if v not in (None, "")}
		for parameter in operation.get("parameters", []):
			values = dict(path=path, query=query).get(parameter["in"])
			if values is not None and parameter.get("required") and not values.get(parameter["name"]):
				raise IntermediarioError(_("{0}: {1} is missing.").format(self.name, parameter["name"]))
		for content in (operation.get("requestBody") or {}).get("content", {}).values():
			self._check_body(content.get("schema") or {}, body or {})
		for key, value in path.items():
			template = template.replace(f"{{{key}}}", quote(cstr(value), safe=""))
		server = operation.get("x-server", "api")
		return method, self.schema["x-servers"][self.settings.environment][server] + template, query

	def _check_body(self, schema: dict, body):
		if ref := schema.get("$ref"):
			schema = self.schema["components"]["schemas"][ref.rsplit("/", 1)[-1]]
		for key in schema.get("required", []):
			if body.get(key) in (None, ""):
				raise IntermediarioError(_("{0}: {1} is missing.").format(self.name, key))
		for key, value in body.items():
			if schema.get("properties") and key not in schema["properties"]:
				raise IntermediarioError(_("{0}: unknown field {1}.").format(self.name, key))
			if isinstance(value, dict):
				self._check_body(schema["properties"][key], value)

	def call(self, operation_id: str, *, path=None, query=None, body=None, form=None, signed_in=True, raw=False):
		"""Run an operation of the schema. `raw` returns bytes instead of JSON.

		Raises EsitoIncerto when the operation sends something and the answer does not say
		whether it was done.
		"""
		method, url, query = self.build(operation_id, path, query, form or body)
		operation = self.operations[operation_id][2]
		uncertain = EsitoIncerto if operation.get("x-sends") else IntermediarioError
		for attempt in (1, 2):
			headers = {"Accept": "*/*" if raw else "application/json"}
			if signed_in:
				headers.update(self.auth_headers(self.token()))
			self._throttle(operation)
			try:
				response = requests.request(
					method, url, params=query, json=body, data=form, headers=headers, timeout=TIMEOUT, allow_redirects=False
				)
			except requests.ConnectTimeout:
				raise IntermediarioError(_("{0} does not answer.").format(self.name)) from None
			except requests.RequestException as e:
				# the exception text may hold the URL: only its type is kept
				raise uncertain(_("{0}: connection error ({1}).").format(self.name, type(e).__name__)) from None
			if response.status_code == 401 and signed_in and attempt == 1:
				self.clear_token()
				continue
			break

		if response.status_code == 429:
			raise IntermediarioError(_("{0}: too many requests, try again later.").format(self.name))
		if response.status_code >= 500:
			raise uncertain(_("{0}: server error {1}.").format(self.name, response.status_code))
		if response.status_code >= 300:
			raise IntermediarioError(f"{self.name}: HTTP {response.status_code} {self.error_text(response)}".strip())
		if raw:
			return response.content
		if not response.content:
			return {}
		try:
			return response.json()
		except ValueError:
			raise uncertain(_("{0}: unreadable answer.").format(self.name)) from None

	def _throttle(self, operation: dict):
		group = operation.get("x-rate-group")
		per_minute = cint((self.schema.get("x-rate-limits") or {}).get(group))
		if not per_minute:
			return
		wait = self._last_call.get(group, 0) + 60 / per_minute - time.monotonic()
		if wait > 0:
			time.sleep(wait)
		self._last_call[group] = time.monotonic()

	@staticmethod
	def error_text(response) -> str:
		try:
			data = response.json()
		except ValueError:
			return ""
		if not isinstance(data, dict):
			return ""
		for key in ("error_description", "errorDescription", "message", "detail", "title", "error"):
			if data.get(key):
				return cstr(data[key])[:300]
		return ""

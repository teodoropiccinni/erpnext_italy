"""Providers against fake HTTP answers (fictitious data): no request leaves the tests."""

import base64
import json
from unittest.mock import patch

import frappe
import requests
from frappe.tests import UnitTestCase

from erpnext_italy import intermediari as i
from erpnext_italy.intermediari import EsitoIncerto, IntermediarioError, IntermediariFatturaPA


class Settings(frappe._dict):
	def get_password(self, _field):
		return "secret"


def settings(provider, **values):
	return Settings(
		name="Test Co", company="Test Co", provider=provider, environment="Demo", username="test", tax_id="IT01234567890",
		aoo_uid="11111111-1111-1111-1111-111111111111", uo_uid="ABCDE", **values,
	)


def answer(data=None, status=200, content=None):
	response = requests.Response()
	response.status_code = status
	response._content = content if content is not None else json.dumps(data).encode()
	return response


class TestIntermediari(UnitTestCase):
	def setUp(self):
		self.calls = []
		for target in ("token", "_throttle"):
			mock = patch.object(IntermediariFatturaPA, target, return_value="TOKEN")
			mock.start()
			self.addCleanup(mock.stop)

	def provider(self, name, *answers):
		queue = list(answers)

		def request(method, url, **kwargs):
			self.calls.append((method, url, kwargs))
			item = queue.pop(0)
			if isinstance(item, Exception):
				raise item
			return item

		mock = patch("erpnext_italy.intermediari.requests.request", request)
		mock.start()
		self.addCleanup(mock.stop)
		return IntermediariFatturaPA.for_settings(settings(name))

	def test_abstract(self):
		self.assertRaises(TypeError, IntermediariFatturaPA, settings("Aruba"))
		self.assertEqual(set(IntermediariFatturaPA.providers()), {"Aruba", "Arxivar IX-FE"})

	def test_schemas_have_both_environments(self):
		for cls in IntermediariFatturaPA.providers().values():
			schema = i.load_schema(cls.schema_name)
			for environment in ("Demo", "Production"):
				for url in schema["x-servers"][environment].values():
					self.assertTrue(url.startswith("https://"))
			self.assertNotEqual(schema["x-servers"]["Demo"], schema["x-servers"]["Production"])

	def test_aruba_send(self):
		aruba = self.provider("Aruba", answer(dict(errorCode="0000", uploadFileName="IT1_a.xml.p7m")))
		news = aruba.send("IT1_00001.xml", b"<x/>", "rec1")
		self.assertEqual((news.status, news.file_name), (i.TAKEN_OVER, "IT1_a.xml.p7m"))
		method, url, kwargs = self.calls[0]
		self.assertEqual((method, url), ("post", "https://demows.fatturazioneelettronica.aruba.it/services/invoice/upload"))
		self.assertEqual(base64.b64decode(kwargs["json"]["dataFile"]), b"<x/>")
		self.assertEqual(kwargs["headers"]["Authorization"], "Bearer TOKEN")

	def test_send_failures(self):
		"""Refused: nothing sent. No clear answer: it may have been sent."""
		for result, uncertain in (
			(answer(dict(errorCode="0092", errorDescription="XSD")), False),
			(answer(dict(errorCode="0034", errorDescription="already sent")), True),
			(answer({}, status=400), False),
			(answer({}, status=429), False),
			(answer({}, status=502), True),
			(answer(content=b"<html>"), True),
			(requests.ReadTimeout(), True),
			(requests.ConnectionError(), True),
			(requests.ConnectTimeout(), False),
		):
			with self.subTest(result=result):
				with self.assertRaises(IntermediarioError) as error:
					self.provider("Aruba", result).send("a.xml", b"<x/>", "rec")
				self.assertEqual(isinstance(error.exception, EsitoIncerto), uncertain)

	def test_expired_token_is_renewed_once(self):
		with patch.object(IntermediariFatturaPA, "clear_token") as clear:
			self.provider(
				"Aruba", answer({}, 401), answer(dict(vatCode="01234567890")), answer(dict(errorCode="0000"))
			).test()
			self.assertEqual(clear.call_count, 1)
			self.assertRaises(IntermediarioError, self.provider("Aruba", answer({}, 401), answer({}, 401)).test)

	def test_aruba_without_delegation(self):
		"""A Base account signs in, then every invoice call answers 0093: the test must say so."""
		no_delegation = dict(errorCode="0093", errorDescription="Errore deleghe utente")
		aruba = self.provider("Aruba", answer(dict(vatCode="01234567890")), answer(no_delegation))
		with self.assertRaises(IntermediarioError) as error:
			aruba.test()
		self.assertIn("Premium", str(error.exception))
		self.assertEqual(self.calls[1][1].rsplit("/", 2)[-2:], ["out", "findByUsername"])
		self.assertEqual(self.calls[1][2]["params"]["size"], 1)
		with self.assertRaises(IntermediarioError) as error:
			list(self.provider("Aruba", answer(no_delegation)).sent("2026-01-01", lambda *a: False))
		self.assertIn("Premium", str(error.exception))

	def test_aruba_received(self):
		def row(name):
			return dict(id=name, filename=name, idSdi="9", invoices=[dict(number="1", status="Inviata")])

		aruba = self.provider(
			"Aruba",
			answer(dict(errorCode="0000", last=False, content=[row("old.xml"), row("new.xml.p7m")])),
			answer(dict(errorCode=None, unsignedFile=base64.b64encode(b"<F/>").decode())),
			answer(dict(errorCode="0000", last=True, content=[])),
		)
		files = list(aruba.received("2026-01-01", lambda name, _id, _sdi: name == "old.xml"))
		self.assertEqual([(f.file_name, f.content, f.status) for f in files], [("new.xml.p7m", b"<F/>", i.RECEIVED)])
		self.assertEqual(self.calls[0][2]["params"]["vatcodeReceiver"], "01234567890")
		self.assertEqual(self.calls[0][2]["params"]["startDate"], "2026-01-01T00:00:00.000Z")

	def test_aruba_status(self):
		data = dict(errorCode=None, id="5", idSdi="77", filename="a.xml", invoices=[dict(status="Non consegnata")])
		record = frappe._dict(name="r", provider_file_name="a.xml", status=i.SENT)
		news = self.provider("Aruba", answer(data)).updates([record])["r"]
		self.assertEqual((news.status, news.sdi_id), (i.NOT_DELIVERED, "77"))

	def test_arxivar_send(self):
		news = self.provider("Arxivar IX-FE", answer(dict(invoiceUID="uid-1"))).send("a.xml", b"<x/>", "rec1")
		self.assertEqual((news.status, news.provider_id), (i.TAKEN_OVER, "uid-1"))
		_method, url, kwargs = self.calls[0]
		self.assertEqual(
			url,
			"https://ixapidemo.arxivar.it/Invoice/api/v3.1/transmission/upload"
			"/aoos/11111111-1111-1111-1111-111111111111/uos/ABCDE/invoices",
		)
		self.assertEqual(kwargs["json"]["externalId"], "rec1")

	def test_arxivar_queue(self):
		"""Notifications are acknowledged only when the caller says they are saved."""
		rejection = dict(
			notificationType="REJECTION_B2B", invoiceUID="uid-1", exchangeSystemUID="77",
			b2bNotifications=dict(rejection=dict(errors=[dict(code="00404", description="duplicate")])),
		)
		arxivar = self.provider(
			"Arxivar IX-FE", answer(dict(notifications=[rejection], ackUID="ack-1")), answer(content=b"")
		)
		arxivar.settings.transmission_subscription = "sub-1"
		news = arxivar.updates([frappe._dict(name="r", provider_id="uid-1")])["r"]
		self.assertEqual((news.status, news.sdi_id, news.message), (i.REJECTED, "77", "00404: duplicate"))
		self.assertEqual(len(self.calls), 1)
		self.assertTrue(arxivar.confirm())
		self.assertFalse(arxivar.confirm())
		self.assertTrue(self.calls[1][1].endswith("/subscriptions/sub-1/acks/ack-1"))

	def test_requests_are_checked_against_the_schema(self):
		aruba = self.provider("Aruba")
		self.assertRaises(IntermediarioError, aruba.build, "findSent")
		self.assertRaises(IntermediarioError, aruba.build, "uploadInvoice", body=dict(dataFile="x", wrong=1))
		arxivar = IntermediariFatturaPA.for_settings(settings("Arxivar IX-FE"))
		self.assertRaises(
			IntermediarioError, arxivar.build, "TransmissionUploadInvoice", path=arxivar._unit, body=dict(invoiceFile=dict(name="a"))
		)

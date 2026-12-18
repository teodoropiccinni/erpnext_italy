"""E-invoices to and from SDI through the intermediary of the company.

Sending is always started by a user and never twice: the attempt is saved before the
provider is called, and an attempt without a clear answer ("To Verify") blocks the next
one until the provider has said whether it has the invoice.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, cstr, flt, get_datetime, now_datetime

from erpnext_italy import intermediari as i
from erpnext_italy.einvoice import strip_country
from erpnext_italy.fatturapa import FatturaPA
from erpnext_italy.intermediari import EsitoIncerto, IntermediarioError, IntermediariFatturaPA
from erpnext_italy.intermediari.schedule import next_read

SETTINGS = "Intermediario FatturaPA"
LOG = "Fattura SDI"
PRODUCTION = "Production"
PENDING = (i.SENDING, i.TO_VERIFY, i.TAKEN_OVER, i.SENT)
# final, except for the public administration: it can still accept or refuse
PENDING_PA = (i.NOT_DELIVERED, i.DELIVERED)
PENDING_DAYS = 30
# an upload without answer that the provider does not list after this time never arrived
VERIFY_MINUTES = 15
# pages of a provider's queue in one download
MAX_PAGES = 40


def get_sender(company: str):
	"""The provider that sends the invoices of the company, or None."""
	name = frappe.db.get_value(SETTINGS, {"company": company, "enabled": 1, "use_for_sending": 1})
	return frappe.get_doc(SETTINGS, name) if name else None


def transmitter(company: str) -> str | None:
	"""IdTrasmittente required by the intermediary of the company."""
	provider = frappe.db.get_value(SETTINGS, {"company": company, "enabled": 1, "use_for_sending": 1}, "provider")
	cls = IntermediariFatturaPA.providers().get(provider)
	return cls.transmitter if cls else None


def issued_record(invoice: str, environment: str = PRODUCTION) -> str | None:
	"""Name of the attempt that issued the invoice, or that may have."""
	return frappe.db.get_value(
		LOG,
		{
			"reference_doctype": "Sales Invoice",
			"reference_name": invoice,
			"direction": "Outgoing",
			"environment": environment,
			"status": ["not in", i.NOT_ISSUED],
		},
	)


@frappe.whitelist()
def form_info(docname: str) -> dict | None:
	"""For the buttons of the Sales Invoice."""
	doc = frappe.get_doc("Sales Invoice", docname)
	doc.check_permission("read")
	settings = get_sender(doc.company)
	if not settings:
		return None
	record = issued_record(doc.name, settings.environment)
	return dict(provider=settings.provider, environment=settings.environment, record=record, can_send=not record)


# ---------- sending ----------


@frappe.whitelist(methods=["POST"])
def send_invoice(docname: str):
	doc = frappe.get_doc("Sales Invoice", docname)
	doc.check_permission("submit")
	settings = get_sender(doc.company)
	if not settings:
		frappe.throw(_("No {0} is enabled for sending for company {1}.").format(_(SETTINGS), doc.company))
	if doc.docstatus != 1:
		frappe.throw(_("Submit the invoice first."))
	if doc.get("original_e_invoice") or doc.get("is_opening") == "Yes" or cint(doc.get("historical_import")):
		frappe.throw(_("Invoice {0} was already issued outside ERPNext.").format(doc.name))

	# two clicks, or two users: the second waits here and then finds the record of the first
	frappe.db.get_value("Sales Invoice", doc.name, "name", for_update=True)
	if record := issued_record(doc.name, settings.environment):
		frappe.throw(
			_("Invoice {0} was already sent: see {1}.").format(doc.name, frappe.utils.get_link_to_form(LOG, record))
		)

	file_name, xml, version = build_xml(doc, settings.environment)
	if errors := version.errors(xml):
		frappe.throw(
			_("The e-invoice does not respect the format {0}:").format(version.version)
			+ "<br>"
			+ "<br>".join(frappe.utils.escape_html(e) for e in errors[:10]),
			title=_("E-Invoice Not Sent"),
		)

	record = new_record(
		settings,
		direction="Outgoing",
		status=i.SENDING,
		reference_doctype="Sales Invoice",
		reference_name=doc.name,
		party_name=doc.customer_name,
		party_tax_id=doc.get("tax_id"),
		invoice_number=doc.name,
		invoice_date=doc.posting_date,
		invoice_total=doc.grand_total,
		spec_version=version.version,
		sent_on=now_datetime(),
		sent_by=frappe.session.user,
	)
	attach_xml(record, file_name, xml)
	set_invoice_status(record)
	frappe.db.commit()  # nosemgrep: the attempt must survive whatever happens next

	try:
		news = IntermediariFatturaPA.for_settings(settings).send(file_name, xml, record.name)
	except EsitoIncerto as e:
		news = i.Aggiornamento(i.TO_VERIFY, message=str(e))
	except IntermediarioError as e:
		news = i.Aggiornamento(i.PROCESSING_ERROR, message=str(e))
	except Exception as e:
		frappe.log_error("SDI: send", reference_doctype=LOG, reference_name=record.name)
		news = i.Aggiornamento(i.TO_VERIFY, message=type(e).__name__)
	frappe.clear_messages()
	update_record(record, news, settings)
	frappe.db.commit()  # nosemgrep
	return dict(record=record.name, status=record.status, message=record.message)


def build_xml(doc, environment: str) -> tuple[str, bytes, FatturaPA]:
	"""The XML with today's format and the intermediary as transmitter.

	The first one is the file attached to the invoice. After a rejection, or after a try in
	Demo, the file gets a new progressive number: SDI refuses a name it has already seen.
	"""
	from erpnext.regional.italy.utils import get_progressive_name_and_number

	from erpnext_italy.einvoice import attach, collect

	version = FatturaPA.for_date()
	if not frappe.db.exists(LOG, {"reference_doctype": "Sales Invoice", "reference_name": doc.name}):
		file = attach(doc)
		with open(file.get_full_path(), "rb") as f:
			return file.file_name, f.read(), version
	doc.company_tax_id = doc.get("company_tax_id") or frappe.get_cached_value("Company", doc.company, "tax_id")
	name, number = get_progressive_name_and_number(doc)
	return f"{name}.xml", version.render(collect(doc, number)), version


# ---------- records ----------


def new_record(settings, **values):
	record = frappe.new_doc(LOG)
	record.update(dict(company=settings.company, provider=settings.provider, environment=settings.environment))
	record.update(values)
	record.file_key = file_key(settings, record.direction, record.get("provider_file_name"))
	return record.insert(ignore_permissions=True)


def file_key(settings, direction, file_name) -> str | None:
	"""Unique in the database: the same file is never saved twice."""
	if not file_name:
		return None
	return "|".join((settings.company, settings.provider, settings.environment, direction, file_name))


def attach_xml(record, file_name: str, content: bytes):
	file = frappe.get_doc(
		dict(
			doctype="File",
			file_name=file_name,
			attached_to_doctype=LOG,
			attached_to_name=record.name,
			attached_to_field="xml_file",
			is_private=1,
			content=content,
		)
	).insert(ignore_permissions=True)
	record.db_set("xml_file", file.file_url, update_modified=False)


def update_record(record, news, settings):
	values = dict(status=news.status, last_check=now_datetime(), message=news.message)
	for field, value in (
		("provider_id", news.provider_id),
		("sdi_id", news.sdi_id),
		("provider_file_name", news.file_name),
	):
		if value:
			values[field] = value
	if news.file_name:
		values["file_key"] = file_key(settings, record.direction, news.file_name)
	record.db_set(values)
	set_invoice_status(record)


def set_invoice_status(record):
	if record.direction != "Outgoing" or record.reference_doctype != "Sales Invoice":
		return
	status = record.status if record.environment == PRODUCTION else f"{record.status} ({record.environment})"
	frappe.db.set_value("Sales Invoice", record.reference_name, "sdi_status", status, update_modified=False)


# ---------- status of the sent invoices ----------


@frappe.whitelist(methods=["POST"])
def check_status(docname: str):
	doc = frappe.get_doc("Sales Invoice", docname)
	doc.check_permission("submit")
	# the provider that sent it, even when another one sends now
	used = frappe.get_all(
		LOG,
		filters={"reference_doctype": "Sales Invoice", "reference_name": doc.name, "direction": "Outgoing"},
		pluck="provider",
		distinct=True,
	)
	for name in frappe.get_all(SETTINGS, {"company": doc.company, "enabled": 1, "provider": ["in", used]}, pluck="name"):
		update_statuses(frappe.get_doc(SETTINGS, name), doc.name)
	return frappe.db.get_value("Sales Invoice", doc.name, "sdi_status")


def update_statuses(settings, invoice: str | None = None):
	filters = {
		"company": settings.company,
		"provider": settings.provider,
		"environment": settings.environment,
		"direction": "Outgoing",
		"sent_on": [">", add_days(now_datetime(), -PENDING_DAYS)],
		"status": ["in", PENDING + PENDING_PA],
	}
	provider = IntermediariFatturaPA.for_settings(settings)
	# a queue gives each notification once, for any invoice: they must all be there
	if invoice and not provider.uses_queue:
		filters.update(reference_doctype="Sales Invoice", reference_name=invoice)
	records = [frappe.get_doc(LOG, name) for name in frappe.get_all(LOG, filters=filters, pluck="name")]
	records = [r for r in records if r.status in PENDING or is_public_administration(r)]
	if not records:
		return

	for record in records:
		if record.status in (i.SENDING, i.TO_VERIFY):
			news = provider.find_sent(record)
			if news:
				update_record(record, news, settings)
			elif get_datetime(record.sent_on) < add_to_date(now_datetime(), minutes=-VERIFY_MINUTES):
				message = _("{0} does not have this invoice: it can be sent again.").format(settings.provider)
				update_record(record, i.Aggiornamento(i.PROCESSING_ERROR, message=message), settings)

	news = provider.updates(records)
	for record in records:
		if record.name in news:
			update_record(record, news[record.name], settings)
	frappe.db.commit()  # nosemgrep: saved before the queue of the provider moves on
	provider.confirm()


def is_public_administration(record) -> bool:
	customer = record.reference_doctype == "Sales Invoice" and frappe.db.get_value(
		"Sales Invoice", record.reference_name, "customer"
	)
	return bool(customer and frappe.get_cached_value("Customer", customer, "is_public_administration"))


# ---------- download ----------


def download(name: str, direction: str, user: str | None = None):
	"""Background job: save the invoices the provider has and ERPNext does not."""
	settings = frappe.get_doc(SETTINGS, name)
	if not settings.enabled:
		return
	count, error = 0, None
	try:
		provider = IntermediariFatturaPA.for_settings(settings)
		source = provider.received if direction == "Incoming" else provider.sent

		def known(file_name, provider_id, sdi_id=None):
			anywhere = dict(company=settings.company, environment=settings.environment, direction=direction)
			common = dict(anywhere, provider=settings.provider)
			return bool(
				# two providers can have the same invoice: SDI gives it one identifier
				(sdi_id and frappe.db.exists(LOG, dict(anywhere, sdi_id=sdi_id)))
				or (file_name and frappe.db.exists(LOG, dict(common, provider_file_name=file_name)))
				or (provider_id and frappe.db.exists(LOG, dict(common, provider_id=provider_id)))
			)

		for _page in range(MAX_PAGES):
			for file in source(settings.sync_from, known):
				save_file(settings, direction, file)
				count += 1
				frappe.db.commit()  # nosemgrep: a long download keeps what it has
			if not provider.confirm():
				break
	except Exception as e:
		frappe.db.rollback()
		error = str(e) if isinstance(e, frappe.ValidationError) else type(e).__name__
		if not isinstance(e, IntermediarioError):
			frappe.log_error("SDI: download", reference_doctype=SETTINGS, reference_name=settings.name)
	settings.db_set(dict(last_sync=now_datetime(), last_error=error), update_modified=False)
	frappe.db.commit()  # nosemgrep
	if user:
		message = error or _("{0} new invoices downloaded.").format(count)
		frappe.publish_realtime("sdi_download", dict(message=message, error=bool(error)), user=user)
	return count


def save_file(settings, direction: str, file):
	from erpnext_italy.sales_import import parse_invoices
	from erpnext_italy.supplier_import import decode_xml
	from erpnext_italy.utils.p7m import extract_xml_from_p7m

	content, name, message, invoices = file.content, file.file_name, None, []
	try:
		if name.lower().endswith(".p7m") and not content.lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"<"):
			content = extract_xml_from_p7m(content)
		invoices = parse_invoices(decode_xml(content))
		if not invoices:
			message = _("Not an e-invoice.")
		elif len(invoices) != 1:
			message = _("The file holds {0} invoices: enter them by hand.").format(len(invoices))
	except Exception as e:
		message = _("Unreadable file: {0}").format(type(e).__name__)
	data = invoices[0] if invoices else {}
	party = data.get("seller" if direction == "Incoming" else "buyer") or {}
	tax_id = f"{party['country']}{party['vat_code']}" if party.get("vat_code") else party.get("fiscal_code")

	if direction == "Outgoing" and (ours := find_our_attempt(settings, data)):
		# sent from here, but the answer with the file name never came
		return update_record(
			ours, i.Aggiornamento(file.status, file.provider_id, file.file_name, file.sdi_id), settings
		)
	record = new_record(
		settings,
		direction=direction,
		status=file.status,
		provider_file_name=file.file_name,
		provider_id=file.provider_id,
		sdi_id=file.sdi_id,
		party_name=(party.get("name") or f"{party.get('first_name', '')} {party.get('last_name', '')}".strip())[:140],
		party_tax_id=tax_id,
		invoice_number=data.get("number"),
		invoice_date=data.get("date") or None,
		invoice_total=flt(data.get("total")) * (-1 if data.get("type") in ("TD04", "TD08") else 1),
		message=message,
	)
	attach_xml(record, name[: -len(".p7m")] if name.lower().endswith(".p7m") else name, content)
	link_existing(record)
	return record


def find_our_attempt(settings, data: dict):
	name = data.get("number") and frappe.db.get_value(
		LOG,
		dict(
			company=settings.company,
			environment=settings.environment,
			direction="Outgoing",
			invoice_number=data["number"],
			invoice_date=data["date"],
			provider_file_name=["is", "not set"],
			status=["in", (i.SENDING, i.TO_VERIFY)],
		),
	)
	return frappe.get_doc(LOG, name) if name else None


def link_existing(record) -> str | None:
	"""Link the record to the invoice ERPNext already has."""
	if not record.invoice_number:
		return None
	if record.direction == "Incoming":
		tax_id = cstr(record.party_tax_id)
		suppliers = frappe.get_all(
			"Supplier", filters={"tax_id": ["in", [tax_id, strip_country(tax_id, tax_id[:2])]]}, pluck="name"
		)
		doctype, name = "Purchase Invoice", suppliers and frappe.db.get_value(
			"Purchase Invoice",
			dict(
				company=record.company,
				supplier=["in", suppliers],
				bill_no=record.invoice_number,
				bill_date=record.invoice_date,
				docstatus=["!=", 2],
			),
		)
	else:
		doctype, name = "Sales Invoice", frappe.db.get_value(
			"Sales Invoice", dict(company=record.company, name=record.invoice_number, docstatus=["!=", 2])
		)
	if name:
		record.db_set(dict(reference_doctype=doctype, reference_name=name))
	return name or None


# ---------- drafts from the downloaded files ----------


def _file_of(record):
	name = frappe.db.get_value(
		"File", {"attached_to_doctype": LOG, "attached_to_name": record.name, "file_url": record.xml_file}
	)
	if not name:
		frappe.throw(_("The file of this invoice is missing."))
	return frappe.get_doc("File", name)


def _open_record(name: str, direction: str):
	frappe.db.get_value(LOG, name, "name", for_update=True)
	record = frappe.get_doc(LOG, name)
	record.check_permission("read")
	if record.direction != direction:
		frappe.throw(_("Invalid direction."))
	if record.environment != PRODUCTION:
		frappe.throw(_("Invoices of the Demo environment cannot be imported."))
	if record.reference_name or link_existing(record):
		frappe.throw(_("Already linked to {0}.").format(record.reference_name))
	return record


@frappe.whitelist(methods=["POST"])
def create_purchase_invoice(record: str):
	"""Draft Purchase Invoice, through Import Supplier Invoice."""
	frappe.has_permission("Purchase Invoice", "create", throw=True)
	frappe.has_permission("Import Supplier Invoice", "create", throw=True)
	record = _open_record(record, "Incoming")
	settings = frappe.get_doc(SETTINGS, {"company": record.company, "provider": record.provider})
	for field in ("item_code", "supplier_group", "tax_account", "buying_price_list"):
		if not settings.get(field):
			frappe.throw(
				_("Set {0} on {1}.").format(
					_(settings.meta.get_label(field)), frappe.utils.get_link_to_form(SETTINGS, settings.name)
				)
			)
	series = frappe.get_meta("Import Supplier Invoice").get_field("invoice_series").options or ""
	file = _file_of(record)
	job = frappe.get_doc(
		dict(
			doctype="Import Supplier Invoice",
			company=record.company,
			item_code=settings.item_code,
			supplier_group=settings.supplier_group,
			tax_account=settings.tax_account,
			default_buying_price_list=settings.buying_price_list,
			invoice_series=next((s for s in series.split("\n") if s.strip()), None),
		)
	).insert()
	copy = frappe.get_doc(
		dict(
			doctype="File",
			file_name=file.file_name,
			attached_to_doctype=job.doctype,
			attached_to_name=job.name,
			is_private=1,
			content=file.get_content(encodings=[]),
		)
	).insert()
	job.zip_file = copy.file_url
	job.save()
	job.import_xml_data()
	name = link_existing(record)
	if not name:
		frappe.throw(_("The invoice was not created: see the Error Log."))
	return name


@frappe.whitelist(methods=["POST"])
def create_sales_invoice(record: str, item_code: str, customer_group: str, territory: str):
	"""Draft Sales Invoice of an invoice issued outside ERPNext, with its number."""
	from erpnext_italy.sales_import import create_invoice, parse_invoices
	from erpnext_italy.supplier_import import decode_xml

	frappe.has_permission("Sales Invoice", "create", throw=True)
	record = _open_record(record, "Outgoing")
	if record.status in i.NOT_ISSUED:
		frappe.throw(_("This invoice was never issued: {0}.").format(_(record.status)))
	file = _file_of(record)
	xml = decode_xml(file.get_content(encodings=[]))
	invoices = parse_invoices(xml)
	if len(invoices) != 1:
		frappe.throw(_("The file holds {0} invoices: enter them by hand.").format(len(invoices)))
	options = frappe._dict(
		company=record.company, item_code=item_code, customer_group=customer_group, territory=territory
	)
	invoice = create_invoice(invoices[0], file.file_name, xml, options)
	record.db_set(dict(reference_doctype="Sales Invoice", reference_name=invoice.name))
	set_invoice_status(record)
	return invoice.name


# ---------- events ----------


def sales_invoice_before_cancel(doc, method=None):
	if issued_record(doc.name) and not doc.get("original_e_invoice"):
		frappe.throw(
			_("Invoice {0} was sent to SDI: correct it with a credit note.").format(doc.name),
			title=_("Invoice Already Issued"),
		)


# ---------- scheduled reads ----------


def start_due_reads():
	"""Every 5 minutes: queue the providers whose time has come.

	`next_read` moves on before the job starts, so a read is never queued twice; a time
	missed while the server was off is recovered once.
	"""
	now = now_datetime()
	for name in frappe.get_all(SETTINGS, filters={"enabled": 1, "next_read": ["<=", now]}, pluck="name"):
		settings = frappe.get_doc(SETTINGS, name)
		settings.db_set("next_read", next_read(settings, now), update_modified=False)
		frappe.enqueue(
			"erpnext_italy.sdi.read",
			queue="long",
			timeout=3600,
			job_id=f"sdi-read-{name}",
			deduplicate=True,
			enqueue_after_commit=True,
			name=name,
		)


def read(name: str):
	"""Background job: status of the sent invoices, then the new ones."""
	settings = frappe.get_doc(SETTINGS, name)
	if not settings.enabled:
		return
	try:
		update_statuses(settings)
	except Exception as e:
		frappe.db.rollback()
		if not isinstance(e, IntermediarioError):
			frappe.log_error("SDI: status", reference_doctype=SETTINGS, reference_name=name)
		settings.db_set("last_error", str(e) or type(e).__name__, update_modified=False)
		frappe.db.commit()  # nosemgrep
		return  # most likely the sign-in: not tried again right away
	if settings.use_for_receiving:
		download(name, "Incoming")
		if frappe.db.get_value(SETTINGS, name, "last_error"):
			return
	if IntermediariFatturaPA.for_settings(settings).lists_sent:
		download(name, "Outgoing")

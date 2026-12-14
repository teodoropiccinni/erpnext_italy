"""FatturaPA formats published by the Agenzia delle Entrate.

`FatturaPA` is the abstract class; each version of the technical specifications is a
subclass with its official XSD (in schemas/, unchanged). `FatturaPA.for_date` gives the
one to use when the file is *sent*: SDI checks a file with the rules in force on the day
it arrives, whatever the date of the invoice.

Versions 1.9.1 and 1.10 have the same elements and the same SDI error codes: 1.10 adds the
fiscal regime RF21 and updates the law references in the documentation. A new version needs
a subclass, its XSD and, if elements change, its own `render`.
"""

from abc import ABC, abstractmethod
from datetime import date
from functools import lru_cache
from pathlib import Path

from frappe.utils import getdate, nowdate
from lxml import etree

SCHEMAS = Path(__file__).parent / "schemas"
XMLDSIG = "xmldsig-core-schema.xsd"


class _LocalSchemas(etree.Resolver):
	"""The official XSD imports xmldsig from w3.org: read our copy, never the network."""

	def resolve(self, url, public_id, context):
		if url and url.endswith(XMLDSIG):
			return self.resolve_filename(str(SCHEMAS / XMLDSIG), context)
		return None


@lru_cache(maxsize=None)
def _load_schema(file_name: str) -> etree.XMLSchema:
	parser = etree.XMLParser(no_network=True)
	parser.resolvers.add(_LocalSchemas())
	return etree.XMLSchema(etree.parse(str(SCHEMAS / file_name), parser))


class FatturaPA(ABC):
	"""One version of the technical specifications (ordinary invoice, FPR12 and FPA12)."""

	@property
	@abstractmethod
	def version(self) -> str:
		"""Version of the technical specifications (Allegato A)."""

	@property
	@abstractmethod
	def schema_file(self) -> str:
		"""Official XSD, in schemas/."""

	@property
	@abstractmethod
	def valid_from(self) -> date:
		"""First day SDI accepts it."""

	@staticmethod
	def for_date(day=None) -> "FatturaPA":
		"""The version in force on `day` (default today)."""
		day = getdate(day or nowdate())
		versions = sorted((cls() for cls in FatturaPA.__subclasses__()), key=lambda v: v.valid_from)
		in_force = [v for v in versions if v.valid_from <= day]
		return in_force[-1] if in_force else versions[0]

	@staticmethod
	def for_version(version: str) -> "FatturaPA":
		for cls in FatturaPA.__subclasses__():
			if cls.version == version:
				return cls()
		raise ValueError(f"FatturaPA {version} is not supported")

	def render(self, data: dict) -> bytes:
		"""XML from the data collected by `einvoice.collect`."""
		from erpnext_italy.einvoice import render

		return render(data)

	def errors(self, xml: bytes) -> list[str]:
		"""What the XSD refuses; empty when the file is valid."""
		try:
			document = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))
		except etree.XMLSyntaxError as e:
			return [str(e)]
		schema = _load_schema(self.schema_file)
		if schema.validate(document):
			return []
		return list(dict.fromkeys(error.message for error in schema.error_log))


class FatturaPA191(FatturaPA):
	version = "1.9.1"
	schema_file = "Schema_VFPR12_v1.2.3.xsd"
	valid_from = date(2026, 5, 15)


class FatturaPA110(FatturaPA):
	version = "1.10"
	schema_file = "Schema_VFPR12_v1.2.4.xsd"
	valid_from = date(2027, 1, 11)

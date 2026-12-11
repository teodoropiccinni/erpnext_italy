## ERPNext Italy

App to hold regional code for Italy, built on top of ERPNext.

### Introduction

ERPNext Italy aims to support regional customizations for Italy. The app is built on Frappe, a full-stack, meta-data driven, web framework, and integrates seamlessly with ERPNext, the most agile ERP software.

Some customizations include:
1. Italian E-invoicing -
This feature allows users to generate data from Sales Invoices and returns and then export generated data as XML (zipped for multiple invoices) for uploading to government portals.


2. Import supplier invoices -
ERPNext Italy has a feature to import supplier invoices from XML files provided by suppliers to the government. Using this you can import Supplier e-invoices into ERPNext. The supplier details like supplier names, addresses and purchase invoices will get created automatically in the system from the XML files.

### ERPNext v16 (branch `develop-16`)

ERPNext v16 core still contains the Italian regional module
(`erpnext/regional/italy`): company custom fields, FatturaPA XML generated on
Sales Invoice submit, *Import Supplier Invoice* and the *Electronic Invoice
Register* report. On v16 this app does **not** ship second copies of them (the
2022 copies were removed: two copies of the `doc_events` would attach every
e-invoice twice, and duplicate DocType names break `install-app`). It adds
what core lacks and changes core behaviour only through `regional_overrides`:

- `erpnext_italy.utils.p7m`: extract the FatturaPA XML from signed `.xml.p7m` files
- `after_install` / `after_migrate`: re-run core's Italian custom-field setup when an
  Italian company exists

#### Regime forfettario (RF19)

Company → section **Regime Forfettario** (shown when Fiscal Regime is RF19):

| Group | Fields |
|---|---|
| Legal form | `legal_form` (in the E-Invoicing section); RF19 only for DI / LP |
| Regime | start year, substitute tax rate 5/15 %, ATECO code, profitability coefficient (from the ATECO code), revenue limit (85,000) |
| VAT | Natura (default N2.2), VAT account for the 0% row, law reference (≤ 100 chars), invoice wording |
| Rivalsa | enabled, TipoCassa (default TC22 INPS), rate (4 %), account |
| Stamp duty | automatic, threshold 77.47, amount 2.00, charged to customer, account |

**Create → Regime Forfettario Tax Template** writes "Regime forfettario - ABBR"
(rivalsa row + 0% VAT row with Natura and law reference). On each Sales Invoice of
an RF19 company the app adds those rows when missing, refuses VAT, adds the stamp
duty row above the threshold (removes it below), appends the legal wording to the
terms. Revenue is on a cash basis (art. 1, c. 64): submitting an invoice or a
customer Payment Entry warns when the fees *collected* in the year (customer
payments, not invoices) would pass the limit or 100,000.
Natura sub-codes (N2.1, N2.2, N3.x, N6.x) are added to core's Tax Exemption Reason.

**FatturaPA XML** (`erpnext_italy.einvoice`). Core writes the e-invoice on submit
from a template that reads every non-Actual tax row as VAT (the 4% rivalsa would
become a 4% VAT rate). For RF19 companies the app writes the XML into core's file
right after it (same `IT<P.IVA>_<progressivo>.xml` name and number), and the
**Generate E-Invoice** button calls the same code:

| Element | RF19 content |
|---|---|
| `RegimeFiscale` | RF19 |
| `DettaglioLinee` | net amount per item, `AliquotaIVA` 0.00, `Natura` of the 0% row (N2.2) |
| `DatiCassaPrevidenziale` | rivalsa: `TipoCassa` TC22, `AlCassa`, `ImportoContributoCassa`, `ImponibileCassa` (net total), `AliquotaIVA` 0.00, `Natura` |
| Stamp duty | `DatiBollo` (`BolloVirtuale` SI, 2.00) when due; when charged to the customer also a line with `Natura` N1 (art. 15 DPR 633/72) |
| `DatiRiepilogo` | one per Natura: `ImponibileImporto` = lines + cassa of that Natura (SDI check), `Imposta` 0.00, law reference |
| `Causale` | the invoice wording, in pieces of 200 characters |
| Credit notes | TD04 with positive amounts and `DatiFattureCollegate` |
| `CodiceDestinatario` | customer's code; `0000000` (+ PEC) when missing; `XXXXXXX` for foreign customers (CAP 00000) |

The XML is built with ElementTree in the XSD element order and text is reduced to
the Latin-1 range the schema accepts. Tested against
`Schema_del_file_xml_FatturaPA_v1.2.2.xsd` (set `FATTURAPA_XSD` to run
`tests/test_einvoice.py::test_xsd`). Not covered: signing (`.p7m`) and sending to SDI.

#### Piano dei conti CEE

`erpnext_italy/charts/it_cee.json`: Italian chart of accounts following the
civil-code balance sheet and income statement (artt. 2424-2425 c.c., D.Lgs.
139/2015): 174 accounts, numbered by section (1 Attivo, 2 Patrimonio netto,
3 Passivo, 4 Ricavi, 5 Costi), with ledgers for sole traders and forfettario
professionals (titolare equity, Erario c/imposta sostitutiva, rivalsa INPS and
stamp duty charged to customers, `Rimborsi spesa` for HRMS expense claims).

ERPNext lists chart templates only from its own folder, so it is applied from
the Company form: **Create → Apply Italian CEE Chart of Accounts**
(`erpnext_italy.chart.apply_chart`). Like the Chart of Accounts Importer it works
only before the company's first accounting document; it replaces the accounts,
sets every company default by account number (and the forfettario accounts for
RF19), and rebuilds the forfettario tax template.

### Installation

Using bench, [install ERPNext](https://github.com/frappe/bench#installation) as mentioned here.

Once ERPNext is installed, add ERPNext Italy app to your bench by running

```sh
$ bench get-app --branch develop-16 https://github.com/teodoropiccinni/erpnext_italy.git
```

After that, you can install the app on required site (let's say demo.com )by running

```sh
$ bench --site demo.com install-app erpnext_italy
```

### License

GNU GPL V3. See [license.txt](https://github.com/frappe/erpnext_italy/blob/develop/license.txt) for more information.

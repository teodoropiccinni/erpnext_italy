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
- `erpnext_italy.supplier_import`: extends core's *Import Supplier Invoice* (see below)
- `after_install` / `after_migrate`: re-run core's Italian custom-field setup when an
  Italian company exists

#### Every Italian company

- **IBAN on the e-invoice**: payment rows of a Sales Invoice paid by bank transfer
  (Mode of Payment code MP05) get the company's default Bank Account when empty. A
  chosen account is kept, unless it belongs to another company. Not on credit notes.
- **Province**: Address fills the State Code for the Italian names core does not know
  (Torino, Padova, Genova, Mantova, Livorno, Bolzano, ...).
- **Invoice numbers per company**: use ERPNext's `.ABBR.` in the series, e.g.
  `FT-.ABBR.-.YYYY.-.####`. Same format for every company, one counter each. The
  e-invoice number allows 20 characters, so keep the prefix and the abbreviation short.
- **Credit note numbers**: with Company → *Separate Numbering for Credit Notes* (on by
  default) returns take the first series starting with `NC-` (sales) or `NCA-`
  (purchases), or core's `-RET-` series. When off they follow the invoice series.

**Import Supplier Invoice** (core) is extended for Italian companies: lines worth 0 (notes) are
added to the description of the line before; a single `.xml` can be attached instead of a zip; signed `.xml.p7m` files are imported; cassa previdenziale / rivalsa becomes an item line; for RF19 the VAT
rows go to the expense account of the items (VAT is not deductible); with a single VAT rate
the VAT row shows it, when it gives the same VAT as the XML (otherwise the fixed amount stays); the supplier's
address gets its province; a comment on the draft and on the import warns when the
invoice total differs from the XML. The signature is not verified (SDI already did).
Files with several invoices in one XML (lotti) are not split: check the totals.

**SDI intermediaries** (`erpnext_italy.sdi`): one *Intermediario FatturaPA* per company and provider holds
use (sending, receiving; one sender per company), reading times, environment and credentials; every file sent or received is a *Fattura SDI*.

- **Sending**: button *SDI → Send to SDI* on a submitted Sales Invoice, never automatic. The
  attempt is saved before the call; after an unclear answer (`To Verify`) the invoice cannot
  be sent again until the provider says it does not have it. An invoice sent in Production
  cannot be cancelled, unless SDI or the provider rejected it.
- **Receiving**: *Download → Received Invoices* only fills *Fattura SDI*, linking the invoices
  ERPNext already has (supplier tax ID, number, date). *Create Purchase Invoice* makes a
  draft through Import Supplier Invoice; *Create Sales Invoice* does it for invoices sent
  with the provider's own panel (Aruba only).
- *Read from SDI*, for each provider: by hand, every X hours, every day at set times (optionally Monday to Friday only), or one day a
  week at set times (site time zone). A read updates the status of the sent invoices and downloads the new ones, received and
  (Aruba) sent. A cron every 5 minutes starts the reads that are due.
- *SDI Recipient Code* on Company: search by code or name in a list of about 100 intermediaries
  (`intermediari/codici_sdi.json`). The code tells which intermediary the company uses; a new
  *Intermediario FatturaPA* proposes the matching provider, or says that it is not integrated.
  No official list exists: it comes from third-party lists, so codes outside it are accepted.
- Report *Riconciliazione fatture SDI*: downloaded invoices against ERPNext, both ways: in both,
  to check (other date or total), only on SDI, only in ERPNext.

Where to find it, in the desk and through the API (`/api/v2`, with the user's permissions):

| Function | Desk: *Fattura elettronica* in the ERPNext dock | API |
|---|---|---|
| Recipient code | Company → Details → *SDI* | `PUT document/Company/<name>`, field `sdi_recipient_code`; list: `method/erpnext_italy.intermediari.codici.get_intermediaries` |
| Intermediaries | *SDI Intermediaries*, or Company → *SDI* | `document/Intermediario FatturaPA` |
| Test, download | buttons of the intermediary | `POST document/Intermediario FatturaPA/<name>/method/test_connection`, `.../method/download` (`direction`: Incoming, Outgoing) |
| Downloaded and sent files | *SDI Invoices* | `GET document/Fattura SDI` |
| Drafts | buttons of *Fattura SDI* | `POST method/erpnext_italy.sdi.create_purchase_invoice`, `.create_sales_invoice` |
| Send, status | Sales Invoice → *SDI* | `POST method/erpnext_italy.sdi.send_invoice`, `.check_status` (`docname`) |
| Reconciliation | *SDI Reconciliation* | `method/frappe.desk.query_report.run` |

The menu is the app's own *Sidebar* and *Dock* (`mount_on: erpnext`): a new DocType or report goes there too.

| Class | Role |
|---|---|
| `intermediari.IntermediariFatturaPA` | abstract: sign-in, requests checked against the API schema of the provider (`intermediari/schemas/*.json`), limits, errors |
| `intermediari.aruba.Aruba` | Aruba, written from docs 1.25.0. Premium accounts, or basic ones with a delegation |
| `intermediari.arxivar.Arxivar` | Arxivar IX-FE, API v3.1 (v1 is deprecated). Never tried with a real account: the `Bearer ` prefix of `X-Authorization` is an assumption |
| `fatturapa.FatturaPA` | abstract: format version, official XSD, validation. `FatturaPA.for_date()` gives the one in force on the day of sending |
| `fatturapa.FatturaPA191` | specifications 1.9.1 (XSD 1.2.3), until 10/01/2027 |
| `fatturapa.FatturaPA110` | specifications 1.10 (XSD 1.2.4), from 11/01/2027: adds RF21, same elements and SDI error codes |

To add a provider or a version: a subclass and its schema file.

**Import Sales Invoice** (DocType): drafts from the XML of invoices already issued with
another tool, for RF19 companies. The invoice keeps its number (document name), date and
customer (found by tax ID, or created); rivalsa and stamp duty, also when they are plain
lines, go to their accounts. The original XML is attached; on submit no new e-invoice is
kept, and the total must equal the original's. Not handled: credit notes, invoices with VAT.

**Sales Invoice Series (temporary)** on Company: finish a year with the old numbers, e.g.
`FPR .#./26` until 31/12. Set the counter (`FPR `) to the last number issued before.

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
terms. Quotations get the same rows when *Apply Rivalsa and Stamp Duty on Quotations* is on
(Company → Regime Forfettario; desk and `PUT /api/v2/document/Company/<name>`,
field `forfettario_on_quotations`). Revenue is on a cash basis (art. 1, c. 64): submitting an invoice or a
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
the official XSD of both versions. Signing is left to the intermediary.

#### Ordinary regime and società di capitali (SRL, SRLS, SPA, ...)

**Chart variants.** `it_cee.json` has a base tree (sole traders, forfettario) and
`variants`, applied by `apply_chart` from the company's Fiscal Regime and Legal Form:

| Variant | When | Changes |
|---|---|---|
| `ordinary_vat` | any regime but RF19 | 1220304 IVA a credito, 3300605 IVA a debito, 3300606 liquidazione IVA, 3300609/3300610 split payment |
| `capital_company` | SRL, SRLS, SPA, SAPA, SCARL, CONS, SE, SCE | removes the owner's accounts, imposta sostitutiva and rivalsa INPS; adds crediti verso soci, capitale sociale, riserva legale and other reserves, finanziamenti soci, Erario c/IRES and IRAP (and acconti), compensi e contributi amministratori, IRES/IRAP costs |

**Company checks** (`societa.py`): share capital within the legal limits (SRLS
1-9,999.99, SRL ≥ 1, SPA/SAPA ≥ 50,000); liquidation state defaults to LN; a warning
while the REA data (office, number, capital, sole member) is missing — it must be on
invoices (art. 2250 c.c.) and goes in `IscrizioneREA`.

**VAT templates** (`vat.py`, Company → Create → Italian VAT Templates, also run by
the chart): sales 22% (default), 10%, 5%, 4%; 22% split payment for public
administrations (two rows on 3300609/3300610: ERPNext v16 keys each item's tax rate
by account, so two rows on one account overwrite each other); 0% with Natura and law
reference for art. 10 (N4), exports (N3.1), intra-EU supplies (N3.2), art. 7-ter
services (N2.1), reverse charge (N6.9), art. 15 (N1). Purchases: recoverable VAT at
each rate, reverse charge 22% (VAT credit + VAT debit rows).

**Ritenuta d'acconto** (`ritenuta.py`, Company → Create → Ritenuta d'acconto
Category, also run by the chart): Tax Withholding Category "Ritenuta d'acconto
professionisti 20%" on the net total, no thresholds, account 3300602 per company.
Set it on the professional's Supplier; the Purchase Invoice deducts it.

**E-invoice.** `einvoice.py` writes the XML for every Italian company: per-item VAT
rate and amount, Natura on 0% lines, EsigibilitaIVA (S for split payment, with the
VAT in the document total and the net as payment), N1 lines for other charges,
DatiBollo when VAT-free lines (N1, N2, N3.5, N3.6, N4, N5, N7) exceed 77.47, REA.

**Reports** (module ERPNext Italy):

- *Liquidazione periodica IVA*: month or quarter; IVA esigibile (3300605) − IVA
  detraibile (1220304), ± balance of 3300606 carried over, 1% interest on Q1-Q3,
  F24 code and due date, minimum 25.82; plus ritenute withheld in the period (F24 1040).
  Settlement entries (vouchers posting to 3300606) are left out of the period.
- *Stima imposte IRES e IRAP*: profit before taxes from the GL, IRES 24%, IRAP 3.9% on
  A − B plus non-deductible items, advances paid, balance and next year's advances.
  An estimate: no tax adjustments. CEE chart only.
- *Situazione contabile* (any chart, menu *Fattura elettronica → Tax Reports*): the trial
  balance "a sezioni contrapposte" as Italian accounting programs print it. Stato
  patrimoniale (Attività | Passività, balances up to the To Date) and Conto economico
  (Costi | Ricavi, movements in the period), each account on the side of its balance:
  a fondo ammortamento is printed among the passività, a mastro can appear on both sides.
  Utile or perdita d'esercizio close both sections; Period Closing Vouchers of the period are
  left out; results of earlier years never closed get their own line. Filters: company,
  dates, levels (1 mastro, 2 conto, 3 sottoconto), accounts with zero balance. The print
  (Print / PDF) keeps the two columns. API: `GET /api/method/frappe.desk.query_report.run`
  with `report_name=Situazione contabile` and `filters={"company": …, "from_date": …, "to_date": …}`.

#### Piano dei conti CEE

`erpnext_italy/charts/it_cee.json`: Italian chart of accounts following the
civil-code balance sheet and income statement (artt. 2424-2425 c.c., D.Lgs.
139/2015): 174 accounts, numbered by section (1 Attivo, 2 Patrimonio netto,
3 Passivo, 4 Ricavi, 5 Costi), with ledgers for sole traders and forfettario
professionals (titolare equity, Erario c/imposta sostitutiva, rivalsa INPS and
stamp duty charged to customers, `Rimborsi spesa` for HRMS expense claims).

ERPNext lists chart templates only from its own folder, so it is applied from
the Company form: **Create → Apply Italian Chart of Accounts**, then choose the chart
(`erpnext_italy.chart.apply_chart(company, chart)`; `list_charts(company)` lists them).
Like the Chart of Accounts Importer it works
only before the company's first accounting document; it replaces the accounts,
sets every company default by account number (and the forfettario accounts for
RF19), and rebuilds the forfettario tax template. The chart used is kept in
Company → *Italian Chart of Accounts* (empty on companies set up before: CEE).

#### Piano dei conti eBridge (Buffetti)

`erpnext_italy/charts/it_ebridge.json`: the numbering of eBridge, the Buffetti
accounting program many commercialisti use, so their *situazione contabile* and
ERPNext's speak the same codes: mastro / conto / sottoconto, e.g. `29/15/54
Consulenze Tecniche`, `4/20/104 F.do amm.autovetture`. 232 accounts for società di
capitali in the ordinary VAT regime (not offered to RF19 companies). Customers and
suppliers are the single ledgers `9/5 CLIENTI` and `22/5 FORNITORI`, as in eBridge,
with the parties in ERPNext. Sottoconti numbered 9001 and up are not eBridge codes: they are
added because ERPNext needs them (VAT on sales and purchases, stock, in-transit and
opening accounts, advances, services received not billed); rename them to the
commercialista's code when there is one.

The app finds accounts by CEE number (VAT templates, ritenuta category, *Liquidazione
periodica IVA*); the chart's `number_map` gives the eBridge account for each of them:

| Role | CEE | eBridge |
|---|---|---|
| IVA su vendite | 3300605 | 23/115/9001 |
| IVA su acquisti | 1220304 | 11/45/9001 |
| Liquidazione IVA (Erario c/IVA) | 3300606 | 23/115/1 |
| Split payment (+ / −) | 3300609 / 3300610 | 23/115/9002 / 23/115/9003 |
| Ritenute da versare | 3300602 | 23/115/5 |
| Acconti IRES / IRAP | 1220305 / 1220306 | 11/45/9002 / 11/45/9003 |

*Stima imposte IRES e IRAP* reads CEE groups and does not run on this chart.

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

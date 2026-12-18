"""Italian codes used by the regime forfettario configurator.

Lists that core v16 already has (fiscal regimes, payment modes, VAT
collectability, province codes) stay in erpnext.regional.italy.
"""

# FatturaPA <Natura> (specifiche tecniche 1.6+, mandatory sub-codes since 2021).
# The XML takes the part before the first "-".
NATURA_CODES = [
	"N1-Escluse ex art. 15 DPR 633/72",
	"N2.1-Non soggette ad IVA ai sensi degli artt. da 7 a 7-septies DPR 633/72",
	"N2.2-Non soggette - altri casi",
	"N3.1-Non imponibili - esportazioni",
	"N3.2-Non imponibili - cessioni intracomunitarie",
	"N3.3-Non imponibili - cessioni verso San Marino",
	"N3.4-Non imponibili - operazioni assimilate alle cessioni all'esportazione",
	"N3.5-Non imponibili - a seguito di dichiarazioni d'intento",
	"N3.6-Non imponibili - altre operazioni che non concorrono alla formazione del plafond",
	"N4-Esenti",
	"N5-Regime del margine / IVA non esposta in fattura",
	"N6.1-Inversione contabile - cessione di rottami e altri materiali di recupero",
	"N6.2-Inversione contabile - cessione di oro e argento",
	"N6.3-Inversione contabile - subappalto nel settore edile",
	"N6.4-Inversione contabile - cessione di fabbricati",
	"N6.5-Inversione contabile - cessione di telefoni cellulari",
	"N6.6-Inversione contabile - cessione di prodotti elettronici",
	"N6.7-Inversione contabile - prestazioni comparto edile e settori connessi",
	"N6.8-Inversione contabile - operazioni settore energetico",
	"N6.9-Inversione contabile - altri casi",
	"N7-IVA assolta in altro stato UE",
]

# Core v16's codes without sub-codes (rejected by SDI since 2021). Kept as
# options so documents that already use them still validate.
LEGACY_NATURA_CODES = [
	"N2-Non Soggette",
	"N3-Non Imponibili",
	"N6-Inversione Contabile",
]

NATURA_FORFETTARIO = "N2.2-Non soggette - altri casi"

# <TipoCassa> in <DatiCassaPrevidenziale>
CASSA_TYPES = [
	"TC01-Cassa nazionale previdenza e assistenza avvocati e procuratori legali",
	"TC02-Cassa previdenza dottori commercialisti",
	"TC03-Cassa previdenza e assistenza geometri",
	"TC04-Cassa nazionale previdenza e assistenza ingegneri e architetti liberi professionisti",
	"TC05-Cassa nazionale del notariato",
	"TC06-Cassa nazionale previdenza e assistenza ragionieri e periti commerciali",
	"TC07-Ente nazionale assistenza agenti e rappresentanti di commercio (ENASARCO)",
	"TC08-Ente nazionale previdenza e assistenza consulenti del lavoro (ENPACL)",
	"TC09-Ente nazionale previdenza e assistenza medici (ENPAM)",
	"TC10-Ente nazionale previdenza e assistenza farmacisti (ENPAF)",
	"TC11-Ente nazionale previdenza e assistenza veterinari (ENPAV)",
	"TC12-Ente nazionale previdenza e assistenza impiegati dell'agricoltura (ENPAIA)",
	"TC13-Fondo previdenza impiegati imprese di spedizione e agenzie marittime",
	"TC14-Istituto nazionale previdenza giornalisti italiani (INPGI)",
	"TC15-Opera nazionale assistenza orfani sanitari italiani (ONAOSI)",
	"TC16-Cassa autonoma assistenza integrativa giornalisti italiani (CASAGIT)",
	"TC17-Ente previdenza periti industriali e periti industriali laureati (EPPI)",
	"TC18-Ente previdenza e assistenza pluricategoriale (EPAP)",
	"TC19-Ente nazionale previdenza e assistenza biologi (ENPAB)",
	"TC20-Ente nazionale previdenza e assistenza professione infermieristica (ENPAPI)",
	"TC21-Ente nazionale previdenza e assistenza psicologi (ENPAP)",
	"TC22-INPS",
]

CASSA_INPS = "TC22-INPS"

# Forma giuridica. The regime forfettario is open only to natural persons
# (ditta individuale, lavoratore autonomo / libero professionista).
LEGAL_FORMS = [
	"DI-Ditta individuale",
	"LP-Lavoratore autonomo / libero professionista",
	"SS-Società semplice",
	"SNC-Società in nome collettivo",
	"SAS-Società in accomandita semplice",
	"SRL-Società a responsabilità limitata",
	"SRLS-Società a responsabilità limitata semplificata",
	"SPA-Società per azioni",
	"SAPA-Società in accomandita per azioni",
	"SCARL-Società cooperativa",
	"CONS-Consorzio / Società consortile",
	"SE-Società europea",
	"SCE-Società cooperativa europea",
]

NATURAL_PERSON_LEGAL_FORMS = ("DI", "LP")

# Società di capitali (and consortia/cooperatives with share capital): REA data
# on documents (art. 2250 c.c.), IRES/IRAP, CEE chart variant "capital_company".
CAPITAL_LEGAL_FORMS = ("SRL", "SRLS", "SPA", "SAPA", "SCARL", "CONS", "SE", "SCE")
# share capital limits (art. 2463 / 2463-bis / 2327 c.c.)
SRL_MIN_CAPITAL = 1.0
SRLS_MAX_CAPITAL = 9999.99
SPA_MIN_CAPITAL = 50000.0

# ---------- VAT (ordinary regime) ----------

VAT_RATES = (22, 10, 5, 4)
VAT_STANDARD_RATE = 22
SPLIT_PAYMENT_LAW = "Art. 17-ter DPR 633/72 - scissione dei pagamenti"
# Zero-rate sales templates: (title, Natura code, RiferimentoNormativo ≤ 100 chars)
VAT_ZERO_RATE_SALES = [
	("Esente art. 10", "N4", "Operazione esente art. 10 DPR 633/72"),
	("Non imponibile - esportazione", "N3.1", "Non imponibile art. 8 c.1 DPR 633/72"),
	("Non imponibile - cessione intra-UE", "N3.2", "Non imponibile art. 41 DL 331/93"),
	("Non soggetta - servizi art. 7-ter", "N2.1", "Operazione non soggetta art. 7-ter DPR 633/72"),
	("Inversione contabile", "N6.9", "Inversione contabile art. 17 c.6 DPR 633/72"),
	("Esclusa art. 15", "N1", "Esclusa art. 15 DPR 633/72"),
]
# account numbers in the CEE chart (variant "ordinary_vat")
VAT_DEBIT_ACCOUNT = "3300605"  # Erario c/IVA a debito (sales)
VAT_CREDIT_ACCOUNT = "1220304"  # Erario c/IVA a credito (purchases)
VAT_SETTLEMENT_ACCOUNT = "3300606"  # Erario c/liquidazione IVA
# Split payment: ERPNext v16 keys each item's tax rates by account, so the VAT row and
# the opposite row need two accounts; they net to zero and stay out of the settlement.
SPLIT_VAT_ACCOUNT = "3300609"  # Erario c/IVA in scissione dei pagamenti (+)
SPLIT_REVERSAL_ACCOUNT = "3300610"  # IVA in scissione dei pagamenti a carico dell'ente (-)

# ---------- withholding tax on purchases (sostituto d'imposta) ----------

WITHHOLDING_CATEGORY = "Ritenuta d'acconto professionisti 20%"
WITHHOLDING_RATE = 20.0
WITHHOLDING_ACCOUNT = "3300602"  # Erario c/ritenute da versare
WITHHOLDING_F24_CODE = "1040"

# ---------- accounts with a tax role ----------

# Company field -> account number in the CEE chart. An empty field means the account
# with that number: a company on another chart (e.g. migrated as is) sets the fields.
ROLE_ACCOUNTS = {
	"vat_debit_account": VAT_DEBIT_ACCOUNT,
	"vat_credit_account": VAT_CREDIT_ACCOUNT,
	"vat_settlement_account": VAT_SETTLEMENT_ACCOUNT,
	"split_vat_account": SPLIT_VAT_ACCOUNT,
	"split_reversal_account": SPLIT_REVERSAL_ACCOUNT,
	"withholding_account": WITHHOLDING_ACCOUNT,
}
# each one needs its own account: the settlement report and the split payment rows
# tell them apart by account
VAT_ROLES = (
	"vat_debit_account",
	"vat_credit_account",
	"vat_settlement_account",
	"split_vat_account",
	"split_reversal_account",
)

FORFETTARIO_REGIME = "RF19"
FORFETTARIO_RATES = ("5", "15")
FORFETTARIO_REDUCED_RATE_YEARS = 5  # 5% for the start year and the following four
FORFETTARIO_REVENUE_LIMIT = 85000.0
FORFETTARIO_IMMEDIATE_EXIT = 100000.0  # exceeded: out of the regime from that invoice

BOLLO_THRESHOLD = 77.47
BOLLO_AMOUNT = 2.0

# <RiferimentoNormativo> is at most 100 characters
FORFETTARIO_LAW_REFERENCE = "Art. 1, commi 54-89, L. 190/2014 - Regime forfettario"
FORFETTARIO_INVOICE_NOTE = (
	"Operazione effettuata ai sensi dell'art. 1, commi da 54 a 89, della Legge n. 190/2014 "
	"(regime forfettario), senza applicazione dell'IVA ai sensi dell'art. 1, comma 58. "
	"Compenso non soggetto a ritenuta d'acconto ai sensi dell'art. 1, comma 67, L. 190/2014."
)

# Coefficienti di redditività, L. 190/2014 allegato 4 (as amended by L. 145/2018).
# Checked in order: (ATECO prefixes, coefficient %, group). A prefix matches the
# code's digits with the dots removed ("62.01.00" -> "620100").
ATECO_COEFFICIENTS = [
	(("4781",), 40, "Commercio ambulante di prodotti alimentari e bevande"),
	(("4782", "4783", "4784", "4785", "4786", "4787", "4788", "4789"), 54, "Commercio ambulante di altri prodotti"),
	(("461",), 62, "Intermediari del commercio"),
	(("10", "11"), 40, "Industrie alimentari e delle bevande"),
	(("45", "46", "47"), 40, "Commercio all'ingrosso e al dettaglio"),
	(("41", "42", "43", "68"), 86, "Costruzioni e attività immobiliari"),
	(("55", "56"), 40, "Attività dei servizi di alloggio e di ristorazione"),
	(
		("64", "65", "66", "69", "70", "71", "72", "73", "74", "75", "85", "86", "87", "88"),
		78,
		"Attività professionali, scientifiche, tecniche, sanitarie, di istruzione, servizi finanziari ed assicurativi",
	),
]
ATECO_DEFAULT_COEFFICIENT = (67, "Altre attività economiche")

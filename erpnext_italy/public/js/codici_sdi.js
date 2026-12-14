// Intermediary behind the SDI recipient code of a company.
frappe.provide("erpnext_italy");

erpnext_italy.intermediaries = () =>
	(erpnext_italy._intermediaries ??= frappe
		.xcall("erpnext_italy.intermediari.codici.get_intermediaries")
		.catch((e) => {
			erpnext_italy._intermediaries = null;
			throw e;
		}));

erpnext_italy.intermediary_message = (code, row) => {
	if (!code) return "";
	if (code === "0000000") return __("No intermediary: the invoices arrive by PEC or in the tax portal.");
	if (!row) return __("Code {0} is not in the list: it may still be valid.", [code]);
	const name = row.disputed ? __("{0} (the sources disagree)", [row.name]) : row.name;
	return row.provider
		? __("Intermediary: {0}. ERPNext can connect to it as {1}.", [name, row.provider])
		: __("Intermediary: {0}. ERPNext cannot connect to it yet.", [name]);
};

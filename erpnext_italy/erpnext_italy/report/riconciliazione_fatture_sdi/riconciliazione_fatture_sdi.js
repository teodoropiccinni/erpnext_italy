frappe.query_reports["Riconciliazione fatture SDI"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1,
			default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.year_start() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.year_end() },
		{ fieldname: "kind", label: __("Invoices"), fieldtype: "Select", options: "\nVendita\nAcquisto" },
		{ fieldname: "result", label: __("Result"), fieldtype: "Select",
			options: "\nIn entrambi\nDa controllare\nSolo su SDI\nSolo in ERPNext" },
	],
	formatter(value, row, column, data, default_formatter) {
		const text = default_formatter(value, row, column, data);
		if (column.fieldname !== "result" || !data) return text;
		const color = { "In entrambi": "green", "Da controllare": "orange", "Solo su SDI": "red", "Solo in ERPNext": "blue" }[data.result];
		return `<span class="indicator-pill ${color}">${text}</span>`;
	},
};

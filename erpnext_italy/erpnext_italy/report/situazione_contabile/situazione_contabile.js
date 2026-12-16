frappe.query_reports["Situazione contabile"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.year_start(),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.year_end(),
		},
		{
			fieldname: "depth",
			label: __("Levels"),
			fieldtype: "Select",
			options: [
				{ value: "", label: __("All") },
				{ value: "1", label: __("1 - Mastro") },
				{ value: "2", label: __("2 - Conto") },
				{ value: "3", label: __("3 - Sottoconto") },
			],
		},
		{
			fieldname: "show_zero",
			label: __("Show Accounts with Zero Balance"),
			fieldtype: "Check",
		},
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		const prefix = column.fieldname.slice(0, 2); // "l_" or "r_"
		if (column.fieldname.endsWith("_name") && data[`${prefix}indent`]) {
			value = `<span style="padding-left: ${data[`${prefix}indent`] * 14}px">${value}</span>`;
		}
		if (data[`${prefix}bold`] || data.heading) value = `<b>${value}</b>`;
		return value;
	},
	get_datatable_options(options) {
		return Object.assign(options, { treeView: false, checkboxColumn: false });
	},
};

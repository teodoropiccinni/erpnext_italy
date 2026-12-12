frappe.query_reports["Stima imposte IRES e IRAP"] = {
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
			fieldname: "year",
			label: __("Year"),
			fieldtype: "Int",
			reqd: 1,
			default: new Date().getFullYear(),
		},
		{
			fieldname: "ires_rate",
			label: __("IRES %"),
			fieldtype: "Float",
			default: 24,
		},
		{
			fieldname: "irap_rate",
			label: __("IRAP %"),
			fieldtype: "Float",
			default: 3.9,
		},
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		return data && data.bold ? `<b>${value}</b>` : value;
	},
};

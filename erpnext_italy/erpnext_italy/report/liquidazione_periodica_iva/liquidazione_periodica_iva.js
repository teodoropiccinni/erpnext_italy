frappe.query_reports["Liquidazione periodica IVA"] = {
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
			fieldname: "periodicity",
			label: __("Periodicity"),
			fieldtype: "Select",
			options: "Trimestrale\nMensile",
			reqd: 1,
			default: "Trimestrale",
		},
		{
			fieldname: "period",
			label: __("Quarter / Month"),
			fieldtype: "Int",
			reqd: 1,
			default: Math.floor(new Date().getMonth() / 3) + 1,
		},
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		return data && data.bold ? `<b>${value}</b>` : value;
	},
};

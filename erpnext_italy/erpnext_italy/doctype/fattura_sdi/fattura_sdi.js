frappe.ui.form.on("Fattura SDI", {
	refresh(frm) {
		frm.disable_save();
		if (frm.doc.reference_name || frm.doc.environment !== "Production") return;
		const call = (method, args) =>
			frappe.call({ method: `erpnext_italy.sdi.${method}`, args: { record: frm.doc.name, ...args }, freeze: true });
		if (frm.doc.direction === "Incoming") {
			frm.add_custom_button(__("Create Purchase Invoice"), () =>
				call("create_purchase_invoice").then((r) => frappe.set_route("Form", "Purchase Invoice", r.message))
			).addClass("btn-primary");
		} else if (!["Processing Error", "Rejected by SDI"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Create Sales Invoice"), () =>
				frappe.prompt(
					[
						{ fieldname: "item_code", label: __("Item"), fieldtype: "Link", options: "Item", reqd: 1,
							get_query: () => ({ filters: { is_sales_item: 1, disabled: 0 } }),
							description: __("It decides the income account, so the ATECO activity.") },
						{ fieldname: "customer_group", label: __("Customer Group"), fieldtype: "Link", options: "Customer Group",
							reqd: 1, get_query: () => ({ filters: { is_group: 0 } }) },
						{ fieldname: "territory", label: __("Territory"), fieldtype: "Link", options: "Territory", reqd: 1,
							get_query: () => ({ filters: { is_group: 0 } }) },
					],
					(values) =>
						call("create_sales_invoice", values).then((r) => frappe.set_route("Form", "Sales Invoice", r.message)),
					__("Create Sales Invoice")
				)
			).addClass("btn-primary");
		}
	},
});

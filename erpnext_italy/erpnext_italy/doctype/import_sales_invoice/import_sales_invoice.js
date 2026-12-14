frappe.ui.form.on("Import Sales Invoice", {
	setup(frm) {
		frm.set_query("item_code", () => ({ filters: { is_sales_item: 1, disabled: 0 } }));
		frm.set_query("customer_group", () => ({ filters: { is_group: 0 } }));
		frm.set_query("territory", () => ({ filters: { is_group: 0 } }));
	},

	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Import Invoices"), () => {
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save the document first."));
				return;
			}
			frm.call({ doc: frm.doc, method: "import_invoices", freeze: true }).then(() => frm.reload_doc());
		}).addClass("btn-primary");
	},
});

frappe.ui.form.on("Intermediario FatturaPA", {
	setup(frm) {
		frm.set_query("tax_account", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("supplier_group", () => ({ filters: { is_group: 0 } }));
		frm.set_query("item_code", () => ({ filters: { is_purchase_item: 1, disabled: 0 } }));
		frm.set_query("buying_price_list", () => ({ filters: { buying: 1, enabled: 1 } }));
		frappe.realtime.on("sdi_download", (data) => {
			frappe.show_alert({ message: frappe.utils.escape_html(data.message), indicator: data.error ? "red" : "green" }, 15);
			if (!frm.is_dirty()) frm.reload_doc();
		});
	},

	company(frm) {
		recognise(frm);
	},

	refresh(frm) {
		recognise(frm);
		if (frm.is_new()) return;
		const run = (method, args) => {
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save the document first."));
				return Promise.reject();
			}
			return frm.call({ doc: frm.doc, method, args, freeze: true });
		};
		frm.add_custom_button(__("Test Connection"), () =>
			run("test_connection").then((r) => r.message && frappe.msgprint(frappe.utils.escape_html(r.message)))
		);
		if (!frm.doc.enabled) return;
		const download = (direction) => () =>
			run("download", { direction }).then(() =>
				frappe.show_alert(__("Download started: you will see a message at the end."))
			);
		if (frm.doc.use_for_receiving)
			frm.add_custom_button(__("Received Invoices"), download("Incoming"), __("Download"));
		if (frm.doc.provider === "Aruba")
			frm.add_custom_button(__("Sent Invoices"), download("Outgoing"), __("Download"));
	},
});

// the recipient code of the company tells which provider it uses
async function recognise(frm) {
	frm.set_intro("");
	const company = frm.doc.company;
	if (!company) return;
	const { message } = await frappe.db.get_value("Company", company, "sdi_recipient_code");
	const code = message?.sdi_recipient_code;
	const rows = await erpnext_italy.intermediaries();
	if (frm.doc.company !== company) return;
	frm.set_intro("");
	if (!code) {
		frm.set_intro(__("Set the SDI Recipient Code on the company to recognise its intermediary."), "blue");
		return;
	}
	const row = rows.find((r) => r.code === code);
	if (frm.is_new() && row?.provider && frm.doc.provider !== row.provider) frm.set_value("provider", row.provider);
	frm.set_intro(
		frappe.utils.escape_html(`${code} – ${erpnext_italy.intermediary_message(code, row)}`),
		row?.provider ? "green" : "orange"
	);
}

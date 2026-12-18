frappe.ui.form.on("Sales Invoice", {
	async refresh(frm) {
		if (frm.doc.docstatus !== 1 || frm.doc.original_e_invoice || frm.doc.is_opening === "Yes" || frm.doc.historical_import) return;
		if (!frappe.model.can_submit("Sales Invoice") || !frappe.model.can_read("Fattura SDI")) return;
		const name = frm.doc.name;
		const r = await frappe.call({ method: "erpnext_italy.sdi.form_info", args: { docname: name } });
		const info = r.message;
		if (!info || frm.doc.name !== name) return;

		if (info.record)
			frm.add_custom_button(__("Check Status"), () =>
				frappe.call({ method: "erpnext_italy.sdi.check_status", args: { docname: name }, freeze: true })
					.then(() => frm.reload_doc()), __("SDI"));
		if (info.can_send)
			frm.add_custom_button(__("Send to SDI"), () => {
				const question = info.environment === "Production"
					? __("Send invoice {0} to SDI through {1}? It cannot be undone: corrections need a credit note.", [name.bold(), info.provider])
					: __("Send invoice {0} to the Demo environment of {1}?", [name.bold(), info.provider]);
				frappe.confirm(question, () =>
					frappe.call({ method: "erpnext_italy.sdi.send_invoice", args: { docname: name }, freeze: true })
						.then((res) => {
							const { status, message } = res.message;
							frappe.msgprint({ title: __(status), message: frappe.utils.escape_html(message || ""),
								indicator: status === "Taken Over" ? "green" : "red" });
							frm.reload_doc();
						}));
			}, __("SDI"));
	},
});

frappe.ui.form.on("Company", {
	refresh(frm) {
		const rf19 = (frm.doc.fiscal_regime || "").startsWith("RF19");
		if (frm.is_new() || !rf19) return;

		frm.add_custom_button(
			__("Regime Forfettario Tax Template"),
			() =>
				frappe
					.call({
						method: "erpnext_italy.forfettario.create_tax_template",
						args: { company: frm.doc.name },
						freeze: true,
					})
					.then((r) => {
						if (!r.message) return;
						frappe.show_alert({
							message: __("Tax template {0} updated", [r.message]),
							indicator: "green",
						});
						frappe.set_route("Form", "Sales Taxes and Charges Template", r.message);
					}),
			__("Create")
		);
	},

	ateco_code(frm) {
		// let the server fill the coefficient from the new code on save
		if (frm.doc.ateco_code) frm.set_value("forfettario_coefficient", 0);
	},
});

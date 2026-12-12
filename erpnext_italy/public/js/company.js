frappe.ui.form.on("Company", {
	setup(frm) {
		frm.set_query("income_account", "forfettario_activities", (doc) => ({
			filters: { company: doc.name, root_type: "Income", is_group: 0 },
		}));
	},

	refresh(frm) {
		if (frm.is_new()) return;

		if (frm.doc.country === "Italy") {
			frm.add_custom_button(
				__("Apply Italian CEE Chart of Accounts"),
				() => apply_cee_chart(frm),
				__("Create")
			);
		}

		const rf19 = (frm.doc.fiscal_regime || "").startsWith("RF19");
		if (!rf19) {
			if (frm.doc.country === "Italy" && frm.doc.fiscal_regime) {
				frm.add_custom_button(
					__("Italian VAT Templates"),
					() =>
						frappe
							.call({
								method: "erpnext_italy.vat.create_vat_templates",
								args: { company: frm.doc.name },
								freeze: true,
							})
							.then((r) => {
								if (!r.message) return;
								frappe.show_alert({
									message: __("{0} tax templates created or updated", [r.message.length]),
									indicator: "green",
								});
							}),
					__("Create")
				);
				frm.add_custom_button(
					__("Ritenuta d'acconto Category"),
					() =>
						frappe
							.call({
								method: "erpnext_italy.ritenuta.create_withholding_category",
								args: { company: frm.doc.name },
								freeze: true,
							})
							.then((r) => {
								if (!r.message) return;
								frappe.set_route("Form", "Tax Withholding Category", r.message);
							}),
					__("Create")
				);
			}
			return;
		}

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

function apply_cee_chart(frm) {
	frappe
		.call({
			method: "erpnext_italy.chart.get_chart_status",
			args: { company: frm.doc.name },
		})
		.then(({ message }) => {
			if (message.blocking.length) {
				frappe.msgprint(
					__(
						"The chart of accounts can only be replaced before the first transaction. Found: {0}",
						[message.blocking.join(", ")]
					)
				);
				return;
			}
			frappe.confirm(
				__(
					"Replace the {0} accounts of {1} with the Italian CEE chart (artt. 2424-2425 c.c.)? Tax templates and account defaults of this company are rebuilt.",
					[message.accounts, frm.doc.name.bold()]
				),
				() =>
					frappe
						.call({
							method: "erpnext_italy.chart.apply_chart",
							args: { company: frm.doc.name },
							freeze: true,
							freeze_message: __("Creating accounts…"),
						})
						.then((r) => {
							frappe.show_alert({
								message: __("{0} accounts created", [r.message]),
								indicator: "green",
							});
							frm.reload_doc();
						})
			);
		});
}

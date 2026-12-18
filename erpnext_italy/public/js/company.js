frappe.ui.form.on("Company", {
	setup(frm) {
		frm.set_query("income_account", "forfettario_activities", (doc) => ({
			filters: { company: doc.name, root_type: "Income", is_group: 0 },
		}));
		for (const field of [
			"vat_debit_account",
			"vat_credit_account",
			"vat_settlement_account",
			"split_vat_account",
			"split_reversal_account",
			"withholding_account",
		]) {
			frm.set_query(field, (doc) => ({ filters: { company: doc.name, is_group: 0 } }));
		}
	},

	refresh(frm) {
		show_intermediary(frm);
		show_connections(frm);
		if (frm.is_new()) return;

		if (frm.doc.country === "Italy") {
			frm.add_custom_button(
				__("Apply Italian Chart of Accounts"),
				() => apply_italian_chart(frm),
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

	sdi_recipient_code(frm) {
		show_intermediary(frm);
	},

	ateco_code(frm) {
		// let the server fill the coefficient from the new code on save
		if (frm.doc.ateco_code) frm.set_value("forfettario_coefficient", 0);
	},
});

function show_intermediary(frm) {
	const field = frm.fields_dict.sdi_recipient_code;
	if (!field || frm.doc.country !== "Italy") return;
	// the list is not complete: a code outside it is accepted
	field.df.ignore_validation = 1;
	erpnext_italy.intermediaries().then((rows) => {
		// the control finds the value by its label: the code keeps the labels unique
		field.set_data(rows.map((r) => ({ value: r.code, label: `${r.code} – ${r.name}` })));
		if (field.awesomplete) field.awesomplete.maxItems = rows.length;
		if (field.$input && !field.$input.is(":focus")) field.set_formatted_input(frm.doc.sdi_recipient_code);
		const code = (frm.doc.sdi_recipient_code || "").trim().toUpperCase();
		const row = rows.find((r) => r.code === code);
		field.set_description(
			frappe.utils.escape_html(
				erpnext_italy.intermediary_message(code, row) ||
					__("The code (codice destinatario) given to the suppliers. Search by code or intermediary.")
			)
		);
	});
}

// SDI section: the intermediaries set up for this company
async function show_connections(frm) {
	const field = frm.fields_dict.sdi_intermediaries_html;
	if (!field) return;
	field.$wrapper.empty();
	const doctype = "Intermediario FatturaPA";
	if (frm.is_new() || frm.doc.country !== "Italy" || !frappe.model.can_read(doctype)) return;
	const company = frm.doc.name;
	const rows = await frappe.db.get_list(doctype, {
		filters: { company },
		fields: ["name", "provider", "environment", "enabled", "use_for_sending", "use_for_receiving", "next_read"],
		order_by: "provider",
	});
	if (frm.doc.name !== company) return;

	const esc = frappe.utils.escape_html;
	const $box = $("<div class='form-group'>").appendTo(field.$wrapper.empty());
	$("<label class='control-label'>").text(__("SDI Intermediaries")).appendTo($box);
	for (const row of rows) {
		const uses = [
			__(row.environment),
			row.use_for_sending && __("sending"),
			row.use_for_receiving && __("receiving"),
			row.enabled && row.next_read && __("next read {0}", [frappe.datetime.str_to_user(row.next_read)]),
		].filter(Boolean);
		$(`<div class="mb-2">
			<a href="${frappe.utils.get_form_link(doctype, row.name)}">${esc(row.provider)}</a>
			<span class="indicator-pill ${row.enabled ? "green" : "gray"}">${row.enabled ? __("Enabled") : __("Disabled")}</span>
			<div class="text-muted small">${esc(uses.join(" · "))}</div>
		</div>`).appendTo($box);
	}
	if (!rows.length) $("<p class='text-muted'>").text(__("No intermediary set up yet.")).appendTo($box);

	const button = (label, action) =>
		$("<button type='button' class='btn btn-xs btn-default mr-2'>").text(label).on("click", action).appendTo($box);
	if (frappe.model.can_create(doctype)) button(__("Add Intermediary"), () => frappe.new_doc(doctype, { company }));
	button(__("SDI Invoices"), () => frappe.set_route("List", "Fattura SDI", { company }));
	button(__("SDI Reconciliation"), () =>
		frappe.set_route("query-report", "Riconciliazione fatture SDI", { company })
	);
}

function apply_italian_chart(frm) {
	Promise.all([
		frappe.call({ method: "erpnext_italy.chart.get_chart_status", args: { company: frm.doc.name } }),
		frappe.call({ method: "erpnext_italy.chart.list_charts", args: { company: frm.doc.name } }),
	]).then(([status, charts]) => {
		const { blocking, accounts } = status.message;
		if (blocking.length) {
			frappe.msgprint(
				__("The chart of accounts can only be replaced before the first transaction. Found: {0}", [
					blocking.join(", "),
				])
			);
			return;
		}
		const options = charts.message.filter((c) => c.allowed);
		if (!options.length) {
			frappe.msgprint(__("No Italian chart of accounts fits the fiscal regime of this company."));
			return;
		}
		const describe = (chart) => {
			const c = options.find((o) => o.chart === chart);
			return c ? frappe.utils.escape_html(c.description) : "";
		};
		const first = (options.find((c) => c.current) || options[0]).chart;
		const d = new frappe.ui.Dialog({
			title: __("Apply Italian Chart of Accounts"),
			fields: [
				{
					fieldname: "chart",
					fieldtype: "Select",
					label: __("Chart of Accounts"),
					reqd: 1,
					options: options.map((c) => ({ value: c.chart, label: c.title })),
					default: first,
					onchange: () => d.set_df_property("help", "options", describe(d.get_value("chart"))),
				},
				{ fieldname: "help", fieldtype: "HTML", options: describe(first) },
				{
					fieldname: "warning",
					fieldtype: "HTML",
					options: `<p class="text-muted">${__(
						"The {0} accounts of {1} are replaced. Tax templates and account defaults of this company are rebuilt.",
						[accounts, frappe.utils.escape_html(frm.doc.name).bold()]
					)}</p>`,
				},
			],
			primary_action_label: __("Apply"),
			primary_action({ chart }) {
				d.hide();
				frappe
					.call({
						method: "erpnext_italy.chart.apply_chart",
						args: { company: frm.doc.name, chart },
						freeze: true,
						freeze_message: __("Creating accounts…"),
					})
					.then((r) => {
						frappe.show_alert({ message: __("{0} accounts created", [r.message]), indicator: "green" });
						frm.reload_doc();
					});
			},
		});
		d.show();
	});
}

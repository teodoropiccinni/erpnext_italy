// "Import from XML / ZIP" in the Sales Invoice and Purchase Invoice lists: the import
// DocTypes are otherwise only in the "Fattura elettronica" menu.
// Loaded after ERPNext's own list settings, so its onload is kept and called first.
(() => {
	const targets = {
		"Sales Invoice": "Import Sales Invoice",
		"Purchase Invoice": "Import Supplier Invoice",
	};
	for (const [doctype, importer] of Object.entries(targets)) {
		const settings = (frappe.listview_settings[doctype] ||= {});
		if (settings.__erpnext_italy_import) continue;
		settings.__erpnext_italy_import = true;
		const onload = settings.onload;
		settings.onload = function (listview) {
			onload && onload.apply(this, arguments);
			if (!frappe.model.can_create(importer)) return;
			listview.page.add_inner_button(
				__("Import from XML / ZIP"),
				() => frappe.new_doc(importer),
				__("Create")
			);
		};
	}
})();

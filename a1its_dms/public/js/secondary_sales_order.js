frappe.ui.form.on("Secondary Sales Order", {
    refresh(frm) {
        if (frm.doc.docstatus === 1) {
            if (!frm.doc.material_request) {
                frm.add_custom_button(__("Primary Replenishment (MR)"), () => {
                    frappe.call({
                        method: "a1its_dms.dms_engine.create_primary_replenishment",
                        args: { sso_name: frm.doc.name },
                        callback(r) { if (r.message) { frm.reload_doc(); frappe.set_route("Form", "Material Request", r.message); } }
                    });
                }, __("Create"));
            }
            if (!frm.doc.delivery_note) {
                frm.add_custom_button(__("Distributor Dispatch (DN)"), () => {
                    frappe.call({
                        method: "a1its_dms.dms_engine.create_secondary_delivery",
                        args: { sso_name: frm.doc.name },
                        callback(r) { if (r.message) { frm.reload_doc(); frappe.set_route("Form", "Delivery Note", r.message); } }
                    });
                }, __("Create"));
            }
        }
    }
});

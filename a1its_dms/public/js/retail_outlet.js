frappe.ui.form.on("Retail Outlet", {
    refresh(frm) {
        if (!frm.is_new()) {
            frm.add_custom_button(__("Send WhatsApp Reorder Link"), () => {
                const link = `${window.location.origin}/retailer-order?outlet=${encodeURIComponent(frm.doc.name)}`;
                const digits = String(frm.doc.phone || "").replace(/\D/g, "");
                const waPhone = digits.startsWith("0") ? "27" + digits.slice(1) : digits;
                const msg = encodeURIComponent(`Hi ${frm.doc.owner_name || frm.doc.outlet_name}, place your direct restock order anytime without logging in here: ${link}`);
                window.open(`https://wa.me{waPhone}?text=${msg}`, "_blank", "noopener,noreferrer");
            });
        }
    }
});

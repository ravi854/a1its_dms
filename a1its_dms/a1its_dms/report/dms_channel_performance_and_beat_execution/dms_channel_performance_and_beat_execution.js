frappe.query_reports["DMS Channel Performance & Beat Execution"] = {
    filters: [
        {
            fieldname: "from_date",
            label: __("From Date"),
            fieldtype: "Date",
            default: frappe.datetime.month_start(),
            reqd: 1,
        },
        {
            fieldname: "to_date",
            label: __("To Date"),
            fieldtype: "Date",
            default: frappe.datetime.get_today(),
            reqd: 1,
        },
        {
            fieldname: "distributor_company",
            label: __("Distributor (Company)"),
            fieldtype: "Link",
            options: "Company",
        },
        {
            fieldname: "territory",
            label: __("Territory / Region"),
            fieldtype: "Link",
            options: "Territory",
        },
        {
            fieldname: "sales_rep",
            label: __("Sales Representative"),
            fieldtype: "Link",
            options: "User",
        },
        {
            fieldname: "item_code",
            label: __("Product SKU"),
            fieldtype: "Link",
            options: "Item",
        },
    ],
    formatter(value, row, column, data, default_formatter) {
        value = default_formatter(value, row, column, data);
        if (!data || data.is_total_row) return value;

        if (column.fieldname === "strike_rate_pct") {
            const pct = parseFloat(data.strike_rate_pct || 0);
            const bg = pct >= 70 ? "#dcfce7;color:#166534" : (pct >= 40 ? "#fef3c7;color:#92400e" : "#fee2e2;color:#991b1b");
            return `<span style="background:${bg};padding:2px 8px;border-radius:12px;font-weight:700;font-size:11.5px;">${pct.toFixed(1)}%</span>`;
        }
        if (column.fieldname === "stock_alerts" && parseInt(data.stock_alerts || 0, 10) > 0) {
            return `<span style="background:#fee2e2;color:#991b1b;padding:2px 8px;border-radius:10px;font-weight:700;">${value}</span>`;
        }
        return value;
    },
};

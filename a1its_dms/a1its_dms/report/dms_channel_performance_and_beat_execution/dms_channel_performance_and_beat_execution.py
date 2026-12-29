import frappe
from frappe.utils import flt, cint

def execute(filters=None):
    filters = filters or {}
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    dist_company = filters.get("distributor_company")
    territory = filters.get("territory")
    sales_rep = filters.get("sales_rep")
    item_code = filters.get("item_code")

    columns = [
        {"label": "Sales Representative", "fieldname": "sales_rep", "fieldtype": "Data", "width": 185},
        {"label": "Distributor", "fieldname": "distributor_company", "fieldtype": "Data", "width": 165},
        {"label": "Territory / Region", "fieldname": "territory", "fieldtype": "Data", "width": 140},
        {"label": "GPS Visits", "fieldname": "total_visits", "fieldtype": "Int", "width": 95},
        {"label": "Outlets Covered", "fieldname": "unique_outlets", "fieldtype": "Int", "width": 120},
        {"label": "Avg Visit (Mins)", "fieldname": "avg_visit_mins", "fieldtype": "Float", "precision": 1, "width": 120},
        {"label": "Secondary Orders", "fieldname": "total_orders", "fieldtype": "Int", "width": 130},
        {"label": "Order Strike %", "fieldname": "strike_rate_pct", "fieldtype": "Float", "precision": 1, "width": 115},
        {"label": "Units Sold", "fieldname": "total_qty", "fieldtype": "Float", "precision": 1, "width": 100},
        {"label": "Secondary Sales (R)", "fieldname": "secondary_sales", "fieldtype": "Currency", "width": 150},
        {"label": "Stock Audits", "fieldname": "stock_audits", "fieldtype": "Int", "width": 105},
        {"label": "Low/Stockout Alerts", "fieldname": "stock_alerts", "fieldtype": "Int", "width": 135},
        {"label": "Schemes Pitched", "fieldname": "schemes_pitched", "fieldtype": "Int", "width": 125},
    ]

    if not frappe.db.exists("DocType", "DMS Field Visit"):
        return columns, []

    # Map outlet -> (distributor_company, territory)
    outlet_meta = {}
    for o in frappe.get_all("Retail Outlet", fields=["name", "distributor_company", "territory"]):
        outlet_meta[o.name] = o

    def _matches_scope(outlet_id, row_company=None):
        om = outlet_meta.get(outlet_id, {})
        comp = row_company or om.get("distributor_company") or ""
        terr = om.get("territory") or ""
        if dist_company and comp != dist_company:
            return False, comp, terr
        if territory and terr != territory:
            return False, comp, terr
        return True, comp, terr

    summary = {}
    def _bucket(rep, comp, terr):
        rep_lbl = rep or "Unassigned"
        key = (rep_lbl, comp or "-", terr or "-")
        return summary.setdefault(key, {
            "sales_rep": rep_lbl,
            "distributor_company": comp or "-",
            "territory": terr or "-",
            "total_visits": 0,
            "_outlets": set(),
            "unique_outlets": 0,
            "_dur_sum": 0.0,
            "avg_visit_mins": 0.0,
            "total_orders": 0,
            "strike_rate_pct": 0.0,
            "total_qty": 0.0,
            "secondary_sales": 0.0,
            "stock_audits": 0,
            "stock_alerts": 0,
            "schemes_pitched": 0,
        })

    # 1. GPS Field Visits
    v_filters = {}
    if from_date and to_date:
        v_filters["visit_date"] = ["between", [from_date, to_date]]
    if sales_rep:
        v_filters["sales_rep"] = sales_rep

    for v in frappe.get_all("DMS Field Visit", filters=v_filters, fields=["name", "outlet", "distributor_company", "sales_rep", "duration_minutes"]):
        ok, comp, terr = _matches_scope(v.outlet, v.distributor_company)
        if not ok:
            continue
        b = _bucket(v.sales_rep, comp, terr)
        b["total_visits"] += 1
        if v.outlet:
            b["_outlets"].add(v.outlet)
        b["_dur_sum"] += flt(v.duration_minutes)

    # 2. Secondary Sales Orders (with optional SKU filter)
    o_filters = {"docstatus": 1}
    if from_date and to_date:
        o_filters["order_date"] = ["between", [from_date, to_date]]
    if sales_rep:
        o_filters["sales_rep"] = sales_rep

    orders = frappe.get_all("Secondary Sales Order", filters=o_filters, fields=["name", "outlet", "distributor_company", "sales_rep", "total_qty", "grand_total"])
    item_totals_by_order = {}
    if item_code and orders:
        o_names = [o.name for o in orders]
        for ir in frappe.get_all("Secondary Sales Order Item", filters={"parent": ["in", o_names], "item_code": item_code}, fields=["parent", "qty", "amount"]):
            rec = item_totals_by_order.setdefault(ir.parent, {"qty": 0.0, "amount": 0.0})
            rec["qty"] += flt(ir.qty)
            rec["amount"] += flt(ir.amount)

    for o in orders:
        if item_code and o.name not in item_totals_by_order:
            continue
        ok, comp, terr = _matches_scope(o.outlet, o.distributor_company)
        if not ok:
            continue
        b = _bucket(o.sales_rep, comp, terr)
        b["total_orders"] += 1
        if item_code:
            b["total_qty"] += item_totals_by_order[o.name]["qty"]
            b["secondary_sales"] += item_totals_by_order[o.name]["amount"]
        else:
            b["total_qty"] += flt(o.total_qty)
            b["secondary_sales"] += flt(o.grand_total)

    # 3. Retail Stock Audits
    if frappe.db.exists("DocType", "Retail Stock Audit"):
        sa_filters = {}
        if from_date and to_date:
            sa_filters["audit_date"] = ["between", [from_date, to_date]]
        if item_code:
            sa_filters["item_code"] = item_code
        for sa in frappe.get_all("Retail Stock Audit", filters=sa_filters, fields=["outlet", "distributor_company", "owner", "stock_alert"]):
            if sales_rep and sa.owner != sales_rep:
                continue
            ok, comp, terr = _matches_scope(sa.outlet, sa.distributor_company)
            if not ok:
                continue
            b = _bucket(sa.owner, comp, terr)
            b["stock_audits"] += 1
            if sa.stock_alert and sa.stock_alert != "Healthy":
                b["stock_alerts"] += 1

    # 4. Scheme Communication Logs
    if frappe.db.exists("DocType", "Scheme Communication Log"):
        sc_filters = {}
        if from_date and to_date:
            sc_filters["communicated_date"] = ["between", [from_date, to_date]]
        for sc in frappe.get_all("Scheme Communication Log", filters=sc_filters, fields=["outlet", "distributor_company", "owner"]):
            if sales_rep and sc.owner != sales_rep:
                continue
            ok, comp, terr = _matches_scope(sc.outlet, sc.distributor_company)
            if not ok:
                continue
            b = _bucket(sc.owner, comp, terr)
            b["schemes_pitched"] += 1

    rows = []
    for b in summary.values():
        b["unique_outlets"] = len(b.pop("_outlets"))
        dur_sum = b.pop("_dur_sum")
        b["avg_visit_mins"] = round(dur_sum / b["total_visits"], 1) if b["total_visits"] > 0 else 0.0
        b["strike_rate_pct"] = round((b["total_orders"] / b["total_visits"]) * 100.0, 1) if b["total_visits"] > 0 else 0.0
        b["total_qty"] = round(b["total_qty"], 1)
        b["secondary_sales"] = round(b["secondary_sales"], 2)
        rows.append(b)

    rows.sort(key=lambda x: (-x["secondary_sales"], -x["total_visits"], x["sales_rep"]))

    tot_visits = sum(r["total_visits"] for r in rows)
    tot_orders = sum(r["total_orders"] for r in rows)
    tot_sales = round(sum(r["secondary_sales"] for r in rows), 2)
    tot_alerts = sum(r["stock_alerts"] for r in rows)
    avg_strike = round((tot_orders / tot_visits) * 100.0, 1) if tot_visits > 0 else 0.0

    chart = {
        "data": {
            "labels": [f"{r['sales_rep']} ({r['territory']})" for r in rows[:10]],
            "datasets": [
                {"name": "Secondary Sales (R)", "values": [r["secondary_sales"] for r in rows[:10]]},
                {"name": "GPS Visits", "values": [r["total_visits"] for r in rows[:10]]},
            ],
        },
        "type": "bar",
        "colors": ["#0f766e", "#f59e0b"],
    }

    kpi = [
        {"value": tot_visits, "label": "Total GPS Field Visits", "datatype": "Int", "indicator": "Blue"},
        {"value": tot_orders, "label": "Secondary Orders Booked", "datatype": "Int", "indicator": "Teal"},
        {"value": tot_sales, "label": "Secondary Sales Value", "datatype": "Currency", "indicator": "Green"},
        {"value": avg_strike, "label": "Order Strike Rate %", "datatype": "Percent", "indicator": "Green" if avg_strike >= 50 else "Orange"},
        {"value": tot_alerts, "label": "Low-Stock / Stockout Alerts", "datatype": "Int", "indicator": "Red" if tot_alerts > 0 else "Green"},
    ]

    return columns, rows, None, chart, kpi

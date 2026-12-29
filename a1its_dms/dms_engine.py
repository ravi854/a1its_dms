import math
import frappe
from frappe.utils import flt, cint, time_diff_in_seconds, date_diff, today

def _haversine_meters(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return int(round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))))

def validate_visit(doc, method=None):
    if doc.outlet and doc.checkin_lat and doc.checkin_lng:
        pin = frappe.db.get_value("Retail Outlet", doc.outlet, ["latitude", "longitude", "distributor_company"], as_dict=True)
        if pin:
            if not doc.distributor_company and pin.distributor_company:
                doc.distributor_company = pin.distributor_company
            if pin.latitude and pin.longitude:
                doc.distance_meters = _haversine_meters(
                    flt(doc.checkin_lat), flt(doc.checkin_lng),
                    flt(pin.latitude), flt(pin.longitude),
                )

    if doc.checkin_time and doc.checkout_time:
        secs = max(0, time_diff_in_seconds(doc.checkout_time, doc.checkin_time))
        doc.duration_minutes = int(round(secs / 60.0))
        if doc.status == "Checked In":
            doc.status = "Completed"

def validate_order(doc, method=None):
    if doc.outlet and not doc.distributor_company:
        doc.distributor_company = frappe.db.get_value("Retail Outlet", doc.outlet, "distributor_company")

    scheme_disc = 0.0
    if doc.applied_scheme:
        scheme_disc = flt(frappe.db.get_value("Trade Scheme", doc.applied_scheme, "discount_percent"))

    tot_qty = 0.0
    tot_amt = 0.0
    for row in (doc.items or []):
        if scheme_disc > 0 and not flt(row.discount_pct):
            row.discount_pct = scheme_disc
        gross = flt(row.qty) * flt(row.rate)
        row.amount = round(gross * (1.0 - (flt(row.discount_pct) / 100.0)), 2)
        tot_qty += flt(row.qty)
        tot_amt += flt(row.amount)

    doc.total_qty = round(tot_qty, 2)
    doc.grand_total = round(tot_amt, 2)

def submit_order(doc, method=None):
    if doc.distributor_warehouse:
        for row in (doc.items or []):
            avail = flt(frappe.db.get_value("Bin", {"item_code": row.item_code, "warehouse": doc.distributor_warehouse}, "actual_qty"))
            if avail < flt(row.qty):
                frappe.msgprint(
                    f"Low Distributor Stock for {row.item_code}: Available {avail}, Ordered {row.qty}",
                    indicator="orange",
                    alert=True,
                )

def validate_stock_audit(doc, method=None):
    if doc.outlet and not doc.distributor_company:
        doc.distributor_company = frappe.db.get_value("Retail Outlet", doc.outlet, "distributor_company")

    qty = flt(doc.closing_qty)
    thresh = flt(doc.min_threshold)
    if qty <= 0:
        doc.stock_alert = "Stockout (0 Qty)"
    elif doc.nearest_expiry and date_diff(doc.nearest_expiry, today()) <= 30:
        doc.stock_alert = "Near Expiry Warning"
    elif qty <= thresh:
        doc.stock_alert = "Low Stock Alert"
    else:
        doc.stock_alert = "Healthy"

@frappe.whitelist()
def create_primary_replenishment(sso_name):
    sso = frappe.get_doc("Secondary Sales Order", sso_name)
    if sso.material_request and frappe.db.exists("Material Request", sso.material_request):
        return sso.material_request
    wh = sso.distributor_warehouse or frappe.db.get_value("Warehouse", {"company": sso.distributor_company, "is_group": 0}, "name")
    mr = frappe.get_doc({
        "doctype": "Material Request",
        "material_request_type": "Material Transfer",
        "company": sso.distributor_company,
        "schedule_date": sso.order_date,
        "set_warehouse": wh,
        "items": [{"item_code": r.item_code, "qty": flt(r.qty), "schedule_date": sso.order_date, "warehouse": wh} for r in sso.items],
    })
    mr.insert(ignore_permissions=True)
    frappe.db.set_value("Secondary Sales Order", sso.name, "material_request", mr.name)
    frappe.db.commit()
    return mr.name

@frappe.whitelist()
def create_secondary_delivery(sso_name):
    sso = frappe.get_doc("Secondary Sales Order", sso_name)
    if sso.delivery_note and frappe.db.exists("Delivery Note", sso.delivery_note):
        return sso.delivery_note
    outlet = frappe.get_doc("Retail Outlet", sso.outlet)
    cust = outlet.linked_customer
    if not cust or not frappe.db.exists("Customer", cust):
        cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
        tr = outlet.territory or frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
        cdoc = frappe.get_doc({"doctype": "Customer", "customer_name": outlet.outlet_name, "customer_type": "Company", "customer_group": cg, "territory": tr}).insert(ignore_permissions=True)
        cust = cdoc.name
        frappe.db.set_value("Retail Outlet", outlet.name, "linked_customer", cust)
    wh = sso.distributor_warehouse or frappe.db.get_value("Warehouse", {"company": sso.distributor_company, "is_group": 0}, "name")
    dn = frappe.get_doc({
        "doctype": "Delivery Note",
        "customer": cust,
        "company": sso.distributor_company,
        "posting_date": sso.order_date,
        "set_warehouse": wh,
        "items": [{"item_code": r.item_code, "qty": flt(r.qty), "rate": flt(r.rate), "warehouse": wh} for r in sso.items],
    })
    dn.insert(ignore_permissions=True)
    frappe.db.set_value("Secondary Sales Order", sso.name, {"delivery_note": dn.name, "order_status": "Dispatched"})
    frappe.db.commit()
    return dn.name

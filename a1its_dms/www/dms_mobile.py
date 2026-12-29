import json
import frappe
from frappe.utils import today, now_datetime, flt, cint

from frappe.utils.file_manager import save_file

def _attach_base64_photo(b64_data, doctype, docname, fieldname, prefix="dms"):
    if not b64_data or not isinstance(b64_data, str) or "base64," not in b64_data:
        return
    try:
        raw_b64 = b64_data.split("base64,", 1)[1]
        fname = f"{prefix}_{docname}.jpg"
        fdoc = save_file(fname, raw_b64, doctype, docname, decode=True, is_private=0, df=fieldname)
        frappe.db.set_value(doctype, docname, fieldname, fdoc.file_url)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "DMS Photo Attach Failed")

DMS_ALLOWED_ROLES = {
    "System Manager",
    "National Sales Manager (NSM)",
    "Zonal Sales Manager (ZSM)",
    "Regional Sales Manager (RSM)",
    "Area Sales Manager (ASM)",
    "Sales Officer (SO)",
    "Sales Representative (SR)",
}

def _assert_dms_user():
    user = frappe.session.user
    if not user or user == "Guest":
        frappe.throw("Authentication required.", frappe.PermissionError)
    user_roles = set(frappe.get_roles(user))
    if not (user_roles & DMS_ALLOWED_ROLES):
        frappe.throw("You do not have a Field Sales / DMS role assigned.", frappe.PermissionError)
    return user

no_cache = 1

def get_context(context):
    context.no_cache = 1
    context.company_name = frappe.db.get_single_value("Global Defaults", "default_company") or "A1ITS DMS"
    context.current_user = frappe.session.user

@frappe.whitelist()
def get_dms_feed():
    _assert_dms_user()
    outlets = frappe.get_all(
        "Retail Outlet",
        filters={"is_active": 1},
        fields=["name", "outlet_name", "outlet_category", "distributor_company", "territory", "phone", "address", "latitude", "longitude"],
        order_by="outlet_name asc",
        limit_page_length=200,
    )
    items = frappe.get_all(
        "Item",
        filters={"disabled": 0, "is_sales_item": 1},
        fields=["name", "item_name", "standard_rate", "stock_uom"],
        order_by="item_name asc",
        limit_page_length=200,
    )
    schemes = frappe.get_all(
        "Trade Scheme",
        filters={"is_active": 1},
        fields=["name", "scheme_title", "discount_percent", "free_qty_rule", "valid_upto"],
        order_by="valid_upto asc",
        limit_page_length=50,
    )
    open_visit = frappe.db.get_value(
        "DMS Field Visit",
        {"sales_rep": frappe.session.user, "status": "Checked In"},
        ["name", "outlet", "checkin_time", "visit_purpose"],
        as_dict=True,
    )
    followups = frappe.get_all(
        "Scheme Communication Log",
        filters={"retailer_response": ["in", ["Interested (Follow-Up)", "Pending Owner Decision"]]},
        fields=["name", "outlet", "scheme", "retailer_response", "followup_date"],
        order_by="followup_date asc",
        limit_page_length=20,
    )
    territories = frappe.get_all("Territory", filters={"is_group": 0}, pluck="name", order_by="name asc", limit_page_length=100)
    categories = frappe.get_all("Outlet Category", filters={"is_active": 1}, pluck="name", order_by="name asc", limit_page_length=100) if frappe.db.exists("DocType", "Outlet Category") else []
    return {
        "outlets": outlets,
        "territories": territories,
        "categories": categories,
        "items": items,
        "schemes": schemes,
        "open_visit": open_visit,
        "followups": followups,
        "user": frappe.session.user,
    }

@frappe.whitelist()
def sync_dms_action(action_type, payload_json):
    user = _assert_dms_user()
    if payload_json and len(str(payload_json)) > 2_000_000:
        frappe.throw("Payload or photo size exceeds 2 MB limit.")
    rl_key = f"dms_mob_rl:{user}"
    hits = cint(frappe.cache().get_value(rl_key) or 0)
    if hits >= 40:
        frappe.throw("Rate limit exceeded (max 40 field actions per 5 minutes).")
    frappe.cache().set_value(rl_key, hits + 1, expires_in_sec=300)
    data = json.loads(payload_json) if isinstance(payload_json, str) else (payload_json or {})

    if action_type == "create_outlet":
        oname = (data.get("outlet_name") or "").strip()
        if not oname:
            frappe.throw("Enter the Retail Outlet Name.")
        comp = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
        doc = frappe.get_doc({
            "doctype": "Retail Outlet",
            "outlet_name": oname[:120],
            "outlet_category": data.get("outlet_category") or "General Trade / Spaza",
            "distributor_company": comp,
            "territory": data.get("territory") or None,
            "assigned_rep": user,
            "owner_name": (data.get("owner_name") or "")[:80],
            "phone": (data.get("phone") or "")[:40],
            "address": (data.get("address") or "")[:240],
            "latitude": flt(data.get("lat")),
            "longitude": flt(data.get("lng")),
            "is_active": 1,
        })
        doc.insert(ignore_permissions=True)
        _attach_base64_photo(data.get("photo_b64"), "Retail Outlet", doc.name, "storefront_photo", "outlet")
        frappe.db.commit()
        return {"ok": 1, "name": doc.name}

    if action_type == "checkin":
        doc = frappe.get_doc({
            "doctype": "DMS Field Visit",
            "outlet": data.get("outlet"),
            "sales_rep": user,
            "visit_date": data.get("visit_date") or today(),
            "visit_purpose": data.get("visit_purpose") or "Routine Beat Call",
            "status": "Checked In",
            "checkin_time": data.get("checkin_time") or now_datetime(),
            "checkin_lat": flt(data.get("lat")),
            "checkin_lng": flt(data.get("lng")),
            "notes": (data.get("notes") or "")[:300],
        })
        doc.insert(ignore_permissions=True)
        _attach_base64_photo(data.get("photo_b64"), "DMS Field Visit", doc.name, "visit_photo", "visit")
        frappe.db.commit()
        return {"ok": 1, "name": doc.name, "distance_meters": doc.distance_meters}

    if action_type == "checkout":
        vname = data.get("visit_name")
        if vname and frappe.db.exists("DMS Field Visit", vname):
            v = frappe.get_doc("DMS Field Visit", vname)
            v.checkout_time = data.get("checkout_time") or now_datetime()
            v.status = "Completed"
            if data.get("notes"):
                v.notes = ((v.notes or "") + "\n" + data.get("notes")).strip()[:400]
            v.save(ignore_permissions=True)
            frappe.db.commit()
            return {"ok": 1, "duration_minutes": v.duration_minutes}
        return {"ok": 0}

    if action_type == "order":
        rows = data.get("items") or []
        if not rows:
            frappe.throw("Add at least one SKU to the Secondary Sales Order.")
        doc = frappe.get_doc({
            "doctype": "Secondary Sales Order",
            "outlet": data.get("outlet"),
            "sales_rep": user,
            "visit": data.get("visit") or None,
            "order_date": data.get("order_date") or today(),
            "applied_scheme": data.get("applied_scheme") or None,
            "payment_terms": data.get("payment_terms") or "Cash on Delivery (COD)",
            "items": [
                {
                    "item_code": r.get("item_code"),
                    "qty": flt(r.get("qty") or 1),
                    "rate": flt(r.get("rate") or 0),
                    "discount_pct": flt(r.get("discount_pct") or 0),
                }
                for r in rows
            ],
        })
        doc.insert(ignore_permissions=True)
        doc.submit()
        frappe.db.commit()
        return {"ok": 1, "name": doc.name, "grand_total": doc.grand_total}

    if action_type == "stock_audit":
        doc = frappe.get_doc({
            "doctype": "Retail Stock Audit",
            "outlet": data.get("outlet"),
            "visit": data.get("visit") or None,
            "audit_date": data.get("audit_date") or today(),
            "item_code": data.get("item_code"),
            "closing_qty": flt(data.get("closing_qty")),
            "min_threshold": flt(data.get("min_threshold") or 5),
            "shelf_share_pct": flt(data.get("shelf_share_pct") or 0),
            "nearest_expiry": data.get("nearest_expiry") or None,
        })
        doc.insert(ignore_permissions=True)
        frappe.db.commit()
        return {"ok": 1, "name": doc.name, "stock_alert": doc.stock_alert}

    if action_type == "competitor":
        doc = frappe.get_doc({
            "doctype": "Competitor Activity Log",
            "outlet": data.get("outlet"),
            "visit": data.get("visit") or None,
            "log_date": data.get("log_date") or today(),
            "competitor_brand": data.get("competitor_brand"),
            "competitor_sku": data.get("competitor_sku"),
            "competitor_price": flt(data.get("competitor_price")),
            "promo_type": data.get("promo_type") or "Price Cut / Discount",
            "remarks": (data.get("remarks") or "")[:300],
        })
        doc.insert(ignore_permissions=True)
        _attach_base64_photo(data.get("photo_b64"), "Competitor Activity Log", doc.name, "evidence_photo", "comp")
        frappe.db.commit()
        return {"ok": 1, "name": doc.name}

    if action_type == "scheme_log":
        doc = frappe.get_doc({
            "doctype": "Scheme Communication Log",
            "outlet": data.get("outlet"),
            "visit": data.get("visit") or None,
            "scheme": data.get("scheme"),
            "communicated_date": data.get("communicated_date") or today(),
            "retailer_response": data.get("retailer_response") or "Interested (Follow-Up)",
            "followup_date": data.get("followup_date") or None,
            "feedback_notes": (data.get("feedback_notes") or "")[:300],
        })
        doc.insert(ignore_permissions=True)
        _attach_base64_photo(data.get("photo_b64"), "Competitor Activity Log", doc.name, "evidence_photo", "comp")
        frappe.db.commit()
        return {"ok": 1, "name": doc.name}

    frappe.throw("Unsupported DMS action.")

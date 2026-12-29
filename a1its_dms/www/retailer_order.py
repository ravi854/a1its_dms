import hashlib
import hmac
import json
import random
import re
import time
import frappe
from frappe.utils import today, flt, cint

no_cache = 1

def _sign_challenge(ans, ts):
    secret = (frappe.local.conf.get("secret_key") or "a1its-dms-guard").encode("utf-8")
    msg = f"{ans}:{ts}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()

def get_context(context):
    context.no_cache = 1
    context.company_name = frappe.db.get_single_value("Global Defaults", "default_company") or "A1ITS DMS"
    context.preselect_outlet = (frappe.form_dict.get("outlet") or "").strip()
    a = random.randint(2, 9)
    b = random.randint(1, 9)
    ts = str(int(time.time()))
    context.captcha_q = f"{a} + {b}"
    context.captcha_ts = ts
    context.captcha_sig = _sign_challenge(str(a + b), ts)

def _norm_digits(phone):
    d = re.sub(r"\D+", "", str(phone or ""))
    if d.startswith("27") and len(d) >= 11:
        d = "0" + d[2:]
    return d[-9:] if len(d) >= 9 else d

@frappe.whitelist(allow_guest=True)
def get_retailer_catalog(outlet=""):
    orig = frappe.session.user
    switched = orig == "Guest"
    if switched:
        frappe.set_user("Administrator")
    try:
        outlets = frappe.get_all(
            "Retail Outlet",
            filters={"is_active": 1},
            fields=["name", "outlet_name", "territory", "address"],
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
            limit_page_length=30,
        )
        return {"outlets": outlets, "items": items, "schemes": schemes, "preselect": outlet}
    finally:
        if switched:
            frappe.set_user(orig)

@frappe.whitelist(allow_guest=True)
def submit_retailer_order(outlet, phone_verify, items_json, applied_scheme="", payment_terms="Cash on Delivery (COD)", hp="", ans="", ts="", sig=""):
    # 1. Honeypot check
    if (hp or "").strip():
        frappe.throw("Automated submission blocked.")

    # 2. Signed math challenge & timing check (2s min, 15m max)
    ans_clean = str(ans or "").strip()
    ts_int = cint(ts)
    now_int = int(time.time())
    if not ans_clean or not ts_int or (now_int - ts_int) < 2 or (now_int - ts_int) > 900:
        frappe.throw("Security check expired or submitted too quickly. Refresh and try again.")
    if not hmac.compare_digest(_sign_challenge(ans_clean, str(ts_int)), str(sig or "")):
        frappe.throw("Incorrect anti-spam security answer.")

    # 3. Rate limit: max 5 guest orders per 10 minutes per IP / Outlet
    ip = getattr(frappe.local, "request_ip", "0.0.0.0")
    rl_key = f"dms_ro_rl:{ip}:{outlet}"
    hits = cint(frappe.cache().get_value(rl_key) or 0)
    if hits >= 5:
        frappe.throw("Too many reorder requests from this device. Please wait 10 minutes.")
    frappe.cache().set_value(rl_key, hits + 1, expires_in_sec=600)

    orig = frappe.session.user
    switched = orig == "Guest"
    if switched:
        frappe.set_user("Administrator")
    try:
        if not outlet or not frappe.db.exists("Retail Outlet", outlet):
            frappe.throw("Please select a valid Retail Outlet.")

        out_doc = frappe.get_doc("Retail Outlet", outlet)
        reg_digits = _norm_digits(out_doc.phone)
        inp_digits = _norm_digits(phone_verify)
        if not reg_digits or inp_digits != reg_digits:
            frappe.throw("Phone number does not match the registered store phone on file.")

        rows = json.loads(items_json) if isinstance(items_json, str) else (items_json or [])
        if not rows:
            frappe.throw("Please add at least one product to your order.")

        doc = frappe.get_doc({
            "doctype": "Secondary Sales Order",
            "outlet": out_doc.name,
            "distributor_company": out_doc.distributor_company,
            "sales_rep": out_doc.assigned_rep or "Administrator",
            "order_date": today(),
            "applied_scheme": applied_scheme or None,
            "payment_terms": payment_terms or "Cash on Delivery (COD)",
            "items": [
                {
                    "item_code": r.get("item_code"),
                    "qty": flt(r.get("qty") or 1),
                    "rate": flt(r.get("rate") or 0),
                }
                for r in rows
            ],
        })
        doc.insert(ignore_permissions=True)
        doc.submit()
        frappe.db.commit()
        return {"ok": 1, "order_name": doc.name, "grand_total": doc.grand_total}
    finally:
        if switched:
            frappe.set_user(orig)

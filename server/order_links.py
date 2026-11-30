"""קישור הזמנה אישי וקבוע ללקוח קבוע: הלקוח מזוהה לפי הקישור וממלא רק את פרטי ההזמנה."""
import re
import secrets
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from database import get_db

PUBLIC_URL = "https://vezot-fuel.com"
PRODUCTS = ("סולר תחבורה", "נפט", "נוזל גנרטורים וחימום")
TIME_RANGES = ("07:00–09:00", "09:00–11:00", "11:00–13:00", "13:00–15:00", "15:00–17:00", "גמיש — כל שעה")
MAX_DAYS_AHEAD = 60

router = APIRouter()
notify_new_order = None  # main.py מציב כאן את שליחת ההתראה למנהל


def order_url(customer_id: int) -> str:
    """מחזיר את הקישור של הלקוח, ויוצר אותו בפעם הראשונה."""
    with get_db() as conn:
        # UPDATE מותנה כדי ששתי בקשות במקביל לא ייצרו שני קישורים שונים
        conn.execute(
            "UPDATE customers SET order_token=? WHERE id=? AND active=1 AND COALESCE(order_token,'')=''",
            (secrets.token_urlsafe(12), customer_id))
        row = conn.execute("SELECT order_token FROM customers WHERE id=? AND active=1", (customer_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="לקוח לא נמצא")
    return f"{PUBLIC_URL}/order-form/c/{row['order_token']}"


def share_text(customer_name: str, url: str) -> str:
    return (f"שלום {customer_name},\nזה הקישור האישי שלכם להזמנת דלק מוזאת הברכה:\n{url}\n"
            "אפשר לשמור אותו ולהזמין דרכו בכל פעם.")


def handle_link_command(message: str) -> str | None:
    """פקודת בוט למנהל: 'קישור <שם לקוח>'. 'קישור' לבד מחזיר את הקישור ללקוח מזדמן."""
    match = re.fullmatch(r"(?:קישור|לינק)(?:\s+הזמנה|\s+להזמנה)?(?:\s+(.+))?", message.strip())
    if not match:
        return None
    name = (match.group(1) or "").strip()
    if not name:
        return (f"🔗 קישור ללקוח מזדמן:\n{PUBLIC_URL}/order-form/open\n\n"
                "לקישור אישי של לקוח קבוע כתוב: *קישור <שם הלקוח>*")
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, name FROM customers WHERE active=1 AND COALESCE(customer_type,'')<>'חורף' ORDER BY name"
        ).fetchall()
    found = [r for r in rows if name in r["name"]]
    exact = [r for r in found if r["name"].strip() == name]
    if len(exact) == 1:
        found = exact
    if not found:
        return f"לא מצאתי לקוח קבוע בשם \"{name}\"."
    if len(found) > 1:
        names = "\n".join(f"• {r['name']}" for r in found[:10])
        return f"מצאתי כמה לקוחות. כתוב *קישור* והשם המלא:\n{names}"
    return share_text(found[0]["name"], order_url(found[0]["id"]))


def _customer_by_token(conn, token: str):
    if not token:
        return None
    return conn.execute(
        "SELECT * FROM customers WHERE order_token=? AND active=1", (token,)).fetchone()


def _sites(conn, customer) -> list:
    """כתובות הלקוח: הכתובת הראשית ואחריה אתרי האספקה, בלי כפילויות."""
    result, seen = [], set()
    main_address = (customer["site_address"] or "").strip()
    if main_address:
        result.append({"id": "main", "label": main_address, "address": main_address,
                       "area": customer["area"] or ""})
        seen.add(main_address)
    for s in conn.execute("SELECT * FROM customer_sites WHERE customer_id=? AND active=1 ORDER BY id",
                          (customer["id"],)).fetchall():
        address = s["address"].strip()
        if address in seen:
            continue
        seen.add(address)
        label = address if s["name"].strip() == address else f"{s['name']} — {address}"
        result.append({"id": str(s["id"]), "label": label, "address": address, "area": s["city"] or ""})
    return result


def _today() -> date:
    return datetime.now(ZoneInfo("Asia/Jerusalem")).date()


@router.post("/api/customers/{cid}/order-link")
def create_order_link(cid: int):
    url = order_url(cid)
    with get_db() as conn:
        name = conn.execute("SELECT name FROM customers WHERE id=?", (cid,)).fetchone()["name"]
    return {"url": url, "text": share_text(name, url)}


@router.get("/order-form/c/{token}", response_class=HTMLResponse)
def regular_order_form(token: str):
    return FileResponse("static/regular_order_form.html",
                        headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@router.get("/order-form/c/{token}/info")
def regular_order_info(token: str):
    with get_db() as conn:
        c = _customer_by_token(conn, token)
        if not c:
            return {"status": "invalid"}
        sites = [{"id": s["id"], "label": s["label"]} for s in _sites(conn, c)]
        last = conn.execute(
            "SELECT contact_name, contact_phone FROM orders WHERE customer_id=? AND contact_name<>'' "
            "ORDER BY order_date DESC, id DESC LIMIT 1", (c["id"],)).fetchone()
    today = _today()
    if c["order_contact_name"]:
        contact = (c["order_contact_name"], c["order_contact_phone"])
    elif last:
        contact = (last["contact_name"], last["contact_phone"])
    else:
        contact = (c["contact_name"], c["contact_phone"])
    return {"status": "ok", "name": c["name"], "sites": sites, "products": PRODUCTS, "time_ranges": TIME_RANGES,
            "contact_name": contact[0] or "", "contact_phone": contact[1] or "",
            "order_date": (today + timedelta(days=1)).isoformat(), "min_date": today.isoformat(),
            "max_date": (today + timedelta(days=MAX_DAYS_AHEAD)).isoformat()}


@router.post("/order-form/c/{token}")
def submit_regular_order(token: str, body: dict = Body(...)):
    f = {k: str(body.get(k) or "").strip()[:300] for k in
         ("site", "other_address", "contact_name", "contact_phone", "product", "quantity",
          "order_date", "delivery_time", "notes")}

    def bad(detail):
        raise HTTPException(status_code=400, detail=detail)

    if f["product"] not in PRODUCTS:
        bad("נא לבחור מוצר")
    quantity = f["quantity"].replace(",", "")
    if not re.fullmatch(r"[0-9]{1,6}", quantity) or int(quantity) == 0:
        bad("נא להזין כמות בליטרים")
    if not f["contact_name"]:
        bad("נא למלא שם איש קשר")
    if len(re.sub(r"\D", "", f["contact_phone"])) < 9:
        bad("מספר טלפון לא תקין")
    if f["delivery_time"] not in TIME_RANGES:
        bad("נא לבחור טווח שעות")
    try:
        order_date = date.fromisoformat(f["order_date"])
    except ValueError:
        order_date = None
    if not order_date or not (_today() <= order_date <= _today() + timedelta(days=MAX_DAYS_AHEAD)):
        bad("תאריך אספקה לא תקין")

    with get_db() as conn:
        c = _customer_by_token(conn, token)
        if not c:
            raise HTTPException(status_code=404, detail="הקישור אינו תקף")
        if f["site"] == "other":
            address, area = f["other_address"], c["area"] or ""
            if not address:
                bad("נא למלא כתובת אספקה")
        else:
            site = next((s for s in _sites(conn, c) if s["id"] == f["site"]), None)
            if not site:
                bad("נא לבחור כתובת אספקה")
            address, area = site["address"], site["area"]
        # בכתובת חופשית האזור לא ידוע, לכן הנהג נקבע ידנית
        driver = None
        if f["site"] != "other" and area:
            driver = conn.execute("SELECT * FROM drivers WHERE area=? LIMIT 1", (area,)).fetchone()
        driver_id = driver["id"] if driver else None
        iso = order_date.isoformat()
        next_sort = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM orders WHERE driver_id IS ? AND order_date=?",
            (driver_id, iso)).fetchone()[0]
        conn.execute(
            """INSERT INTO orders (customer_id, customer_name, site_address, contact_name, contact_phone, quantity,
                                   driver_id, order_date, delivery_time, extras, sort_order, product)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (c["id"], c["name"], address, f["contact_name"], f["contact_phone"], str(int(quantity)), driver_id, iso,
             f["delivery_time"], f"הערות לקוח: {f['notes']}" if f["notes"] else "", next_sort, f["product"]))
    if notify_new_order:
        notify_new_order({
            "customer_name": f"{c['name']} (קישור אישי) · {f['product']} · {f['delivery_time']}",
            "site_address": address, "quantity": str(int(quantity)), "order_date": iso,
            "driver_name": driver["name"] if driver else "לא שובץ",
        })
    return {"ok": True}

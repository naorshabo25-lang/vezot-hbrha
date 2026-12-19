"""קישור הזמנה אישי וקבוע ללקוח קבוע: הלקוח מזוהה לפי הקישור וממלא רק את פרטי ההזמנה."""
import hashlib
import re
import secrets
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from database import get_db
import zones

PUBLIC_URL = "https://vezot-fuel.com"
PRODUCT = "סולר תחבורה"
TIME_RANGES = ("07:00–09:00", "09:00–11:00", "11:00–13:00", "13:00–15:00", "15:00–17:00", "גמיש — כל שעה")
MAX_DAYS_AHEAD = 60
VEHICLES = ("טנדר (4X4)", "משאית (צינור ארוך עד 35 מטר)")


def order_extras(vehicle: str, notes: str) -> str:
    """שורת התוספות של ההזמנה: סוג הרכב והערות הלקוח. מוצגת לנהג בכרטיס ההזמנה."""
    return " | ".join(p for p in (f"רכב: {vehicle}" if vehicle else "", f"הערות לקוח: {notes}" if notes else "") if p)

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
    if name in ("פרטי", "לקוח פרטי", "ללקוח פרטי", "לפרטי"):
        return f"🏠 קישור ללקוח פרטי:\n{PUBLIC_URL}/order-form/private"
    if not name:
        return (f"🔗 קישור ללקוח מזדמן:\n{PUBLIC_URL}/order-form/open\n\n"
                f"🏠 קישור ללקוח פרטי:\n{PUBLIC_URL}/order-form/private\n\n"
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


# הזמנה שסופקה: סומנה "הושלם", או שתאריכה עבר והיא לא בוטלה
_DELIVERED = "site_address<>'' AND (status='הושלם' OR (order_date < ? AND status<>'בוטל'))"


def _key(address: str) -> str:
    """מפתח להשוואת כתובות שנכתבו קצת אחרת (רווחים, פסיקים, מקפים)."""
    return " ".join(re.sub(r"[,\-–—]", " ", address or "").split())


def remember_sites(conn, before: str):
    """שומר את האתרים מהזמנות שעומדות להימחק בניקוי, כדי שימשיכו להופיע בקישור."""
    # ON CONFLICT עם מיון לפי תאריך: ההזמנה האחרונה קובעת את הנהג
    conn.execute(
        f"""INSERT INTO customer_past_sites (customer_id, address, driver_id, last_date)
            SELECT c.id, TRIM(o.site_address), o.driver_id, o.order_date
            FROM orders o JOIN customers c
              ON c.id=o.customer_id OR (o.customer_id IS NULL AND c.name=o.customer_name AND c.active=1)
            WHERE o.order_date < ? AND {_DELIVERED.replace('site_address', 'o.site_address')}
            ORDER BY o.order_date, o.id
            ON CONFLICT(customer_id, address) DO UPDATE SET
                driver_id=COALESCE(excluded.driver_id, driver_id), last_date=excluded.last_date""",
        (before, _today().isoformat()))


def _sites(conn, customer) -> list:
    """כל כתובות הלקוח בלי כפילויות: הכתובת הראשית, אתרי האספקה, ואתרים שסופקו בעבר."""
    result, seen = [], set()

    def add(site_id, label, address, area="", driver_id=None, also=""):
        key = _key(address)
        if not key or key in seen:
            return
        seen.update({key, _key(also) or key})
        result.append({"id": site_id, "label": label, "address": address, "area": area, "driver_id": driver_id})

    main_address = (customer["site_address"] or "").strip()
    add("main", main_address, main_address, customer["area"] or "")
    for s in conn.execute("SELECT * FROM customer_sites WHERE customer_id=? AND active=1 ORDER BY id",
                          (customer["id"],)).fetchall():
        address, city = s["address"].strip(), (s["city"] or "").strip()
        label = address if s["name"].strip() == address else f"{s['name']} — {address}"
        # בהזמנות מהבוט אותו אתר נשמר כ"עיר, כתובת"
        add(str(s["id"]), label, address, city, also=f"{city}, {address}")
    past = conn.execute(
        f"""SELECT address, driver_id, day FROM (
                SELECT TRIM(site_address) AS address, driver_id, order_date AS day FROM orders
                WHERE (customer_id=? OR (customer_id IS NULL AND customer_name=?)) AND {_DELIVERED}
                UNION ALL
                SELECT address, driver_id, last_date FROM customer_past_sites WHERE customer_id=?)
            ORDER BY day DESC""",
        (customer["id"], customer["name"], _today().isoformat(), customer["id"])).fetchall()
    for r in past:
        site_id = "p" + hashlib.sha1(_key(r["address"]).encode()).hexdigest()[:12]
        add(site_id, r["address"], r["address"], driver_id=r["driver_id"])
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
    return {"status": "ok", "name": c["name"], "sites": sites, "product": PRODUCT, "time_ranges": TIME_RANGES, "vehicles": VEHICLES,
            "contact_name": contact[0] or "", "contact_phone": contact[1] or "",
            "order_date": (today + timedelta(days=1)).isoformat(), "min_date": today.isoformat(),
            "max_date": (today + timedelta(days=MAX_DAYS_AHEAD)).isoformat()}


@router.post("/order-form/c/{token}")
def submit_regular_order(token: str, body: dict = Body(...)):
    f = {k: str(body.get(k) or "").strip()[:300] for k in
         ("site", "other_address", "contact_name", "contact_phone", "quantity",
          "order_date", "delivery_time", "notes", "vehicle")}

    def bad(detail):
        raise HTTPException(status_code=400, detail=detail)

    quantity = f["quantity"].replace(",", "")
    if not re.fullmatch(r"[0-9]{1,6}", quantity) or int(quantity) == 0:
        bad("נא להזין כמות בליטרים")
    if not f["contact_name"]:
        bad("נא למלא שם איש קשר")
    if len(re.sub(r"\D", "", f["contact_phone"])) < 9:
        bad("מספר טלפון לא תקין")
    if f["delivery_time"] not in TIME_RANGES:
        bad("נא לבחור טווח שעות")
    if f["vehicle"] not in VEHICLES:
        bad("נא לבחור סוג רכב")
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
            address, area, site = f["other_address"], "", {}
            if not address:
                bad("נא למלא כתובת אספקה")
        else:
            site = next((s for s in _sites(conn, c) if s["id"] == f["site"]), None)
            if not site:
                bad("נא לבחור כתובת אספקה")
            address, area = site["address"], site["area"]
        # בכתובת חופשית האזור לא ידוע, לכן הנהג נקבע ידנית
        driver = None
        if zones.keep_previous_driver(conn, site.get("driver_id"), area, address):  # הנהג שסיפק שם לאחרונה
            driver = conn.execute("SELECT * FROM drivers WHERE id=?", (site["driver_id"],)).fetchone()
        elif f["site"] != "other" or zones.is_jerusalem(address):
            driver = zones.pick_driver(conn, area if f["site"] != "other" else "ירושלים", address)
        driver_id = driver["id"] if driver else None
        iso = order_date.isoformat()
        next_sort = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM orders WHERE driver_id IS ? AND order_date=?",
            (driver_id, iso)).fetchone()[0]
        order_id = conn.execute(
            """INSERT INTO orders (customer_id, customer_name, site_address, contact_name, contact_phone, quantity,
                                   driver_id, order_date, delivery_time, extras, sort_order, product)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (c["id"], c["name"], address, f["contact_name"], f["contact_phone"], str(int(quantity)), driver_id, iso,
             f["delivery_time"], order_extras(f["vehicle"], f["notes"]), next_sort, PRODUCT)).lastrowid
    if notify_new_order:
        notify_new_order({"order_id": order_id, "source": "מהקישור האישי"})
    return {"ok": True}

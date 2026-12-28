"""מלאי דלק: משאיות (מ"ניהול צי מכליות", fleet_trucks) ומיכלי מגרש, לכל מוצר בנפרד.

לכל משאית נהג קבוע (fleet_trucks.driver_id). הזמנות שהנהג סיפק יורדות מהמשאית שלו.
המלאי מחושב תמיד מהתנועות, לא נשמר כמספר:
  משאית = העמסות אליה − יציאות ממנה − הזמנות שהנהג שלה סיפק (הושלם, כמות בפועל)
  מיכל  = כניסות (קליטה מספק / פריקה ממשאית) − העמסות ממנו
ספירה ידנית נשמרת כתנועת "תיקון ספירה" בהפרש בין המדוד למחושב.

הנהג מדווח העמסות בקישור אישי: /order-form/load/{token}
"""
import re
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from database import get_db

PUBLIC_URL = "https://vezot-fuel.com"
PRODUCTS = ("סולר תחבורה", "נפט", "נוזל גנרטורים וחימום")
MAX_QTY = 60000
BACK_DAYS = 7  # כמה ימים אחורה הנהג יכול לדווח (ולמחוק דיווח שלו)
# סוגי מקום בתנועה: truck=משאית של נהג, tank=מיכל מגרש, ובלי מזהה: terminal=מסוף, supplier=ספק,
# count=תיקון ספירה, customers=אספקות שהועברו לארכיון כשההזמנות נמחקו בניקוי
PLACES_WITH_ID = ("truck", "tank")
PLACES_NO_ID = ("terminal", "supplier", "count", "customers")
PLACE_LABEL = {"terminal": "מסוף", "supplier": "ספק", "count": "תיקון ספירה", "customers": "לקוחות (ארכיון)",
               "old_driver": "נהג (לפני שיוך משאית)"}

router = APIRouter()


def _tz_now() -> datetime:
    return datetime.now(ZoneInfo("Asia/Jerusalem"))


def _now() -> str:
    return _tz_now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return _tz_now().date().isoformat()


def _since() -> str:
    from datetime import timedelta
    return (_tz_now().date() - timedelta(days=BACK_DAYS)).isoformat()


def _driver_moved_at(value) -> str:
    """תאריך הדיווח של הנהג: היום (עם השעה הנוכחית) או עד BACK_DAYS ימים אחורה."""
    day = str(value or "").strip() or _today()
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", day) or not (_since() <= day <= _today()):
        raise HTTPException(status_code=400, detail=f"אפשר לדווח רק עד {BACK_DAYS} ימים אחורה")
    return _now() if day == _today() else f"{day} 12:00:00"


def init_tables(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS yard_tanks (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT NOT NULL,
            product    TEXT NOT NULL DEFAULT 'סולר תחבורה',
            capacity   REAL DEFAULT 0,
            active     INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now', 'localtime'))
        );
        CREATE TABLE IF NOT EXISTS fuel_movements (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            moved_at    TEXT NOT NULL,
            product     TEXT NOT NULL,
            quantity    REAL NOT NULL,
            src_type    TEXT NOT NULL,
            src_id      INTEGER DEFAULT NULL,
            dst_type    TEXT NOT NULL,
            dst_id      INTEGER DEFAULT NULL,
            note        TEXT DEFAULT '',
            reported_by TEXT DEFAULT 'משרד',
            driver_id   INTEGER DEFAULT NULL,
            created_at  TEXT DEFAULT (datetime('now', 'localtime'))
        );
        CREATE INDEX IF NOT EXISTS idx_fuel_mov_src ON fuel_movements(src_type, src_id);
        CREATE INDEX IF NOT EXISTS idx_fuel_mov_dst ON fuel_movements(dst_type, dst_id);
    """)
    try:
        conn.execute("ALTER TABLE drivers ADD COLUMN load_token TEXT DEFAULT ''")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE fuel_movements ADD COLUMN cert_number TEXT DEFAULT ''")
    except Exception:
        pass
    # הזמנות מלפני הפעלת המלאי לא נספרות — הספירה הראשונה קובעת את נקודת ההתחלה
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('inventory_start', ?)", (_today(),))
    # בגרסה הראשונה "truck" היה מזהה נהג — עוברים למזהה משאית לפי הנהג הקבוע שלה
    if not conn.execute("SELECT 1 FROM settings WHERE key='inventory_by_truck'").fetchone():
        trucks = _driver_trucks(conn)
        for side in ("src", "dst"):
            for r in conn.execute(f"SELECT id, {side}_id AS pid FROM fuel_movements WHERE {side}_type='truck'").fetchall():
                tid = trucks.get(r["pid"])
                conn.execute(f"UPDATE fuel_movements SET {side}_type=?, {side}_id=? WHERE id=?",
                             ("truck", tid, r["id"]) if tid else ("old_driver", r["pid"], r["id"]))
        conn.execute("INSERT INTO settings (key, value) VALUES ('inventory_by_truck', '1')")


def _driver_trucks(conn) -> dict:
    """{driver_id: truck_id} — המשאית הקבועה של כל נהג."""
    out = {}
    for r in conn.execute("SELECT id, driver_id FROM fleet_trucks WHERE driver_id IS NOT NULL ORDER BY id"):
        out.setdefault(r["driver_id"], r["id"])
    return out


def truck_of_driver(conn, driver_id):
    return _driver_trucks(conn).get(driver_id)


def _trucks(conn):
    return conn.execute(
        "SELECT t.id, t.name, t.plate_number, t.tanker_volume, t.driver_id, d.name AS driver_name "
        "FROM fleet_trucks t LEFT JOIN drivers d ON d.id=t.driver_id ORDER BY t.name").fetchall()


def truck_label(t) -> str:
    return f"{t['name']} ({t['driver_name']})" if t["driver_name"] else t["name"]


def _start(conn) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key='inventory_start'").fetchone()
    return row["value"] if row else _today()


def norm_product(p: str) -> str:
    p = p or ""
    if "נפט" in p:
        return "נפט"
    if "גנרטור" in p or "חימום" in p:
        return "נוזל גנרטורים וחימום"
    return "סולר תחבורה"


def parse_qty(s) -> float:
    """כמות מטקסט: "1,020" → 1020, טווח "400–1000" → הערך העליון."""
    clean = str(s or "").replace(",", "").strip()
    parts = [p for p in re.split(r"[–\-]", clean) if p.strip()]
    try:
        return float(parts[-1]) if parts else 0.0
    except ValueError:
        m = re.search(r"\d+(?:\.\d+)?", clean)
        return float(m.group()) if m else 0.0


def delivered_qty(order) -> float:
    return parse_qty(order["actual_quantity"]) or parse_qty(order["quantity"])


# ── חישוב מלאי ────────────────────────────────────────────────────────────────

def _empty():
    return {p: 0.0 for p in PRODUCTS}


def _movement_balances(conn) -> dict:
    """{(type, id): {product: qty}} מכל התנועות."""
    bal = {}
    for r in conn.execute("SELECT product, quantity, src_type, src_id, dst_type, dst_id FROM fuel_movements"):
        p = norm_product(r["product"])
        if r["src_type"] in PLACES_WITH_ID:
            bal.setdefault((r["src_type"], r["src_id"]), _empty())[p] -= r["quantity"]
        if r["dst_type"] in PLACES_WITH_ID:
            bal.setdefault((r["dst_type"], r["dst_id"]), _empty())[p] += r["quantity"]
    return bal


def _deliveries(conn, date_from: str, date_to: str = "9999-12-31") -> dict:
    """{driver_id: {product: liters}} מהזמנות שהושלמו בטווח התאריכים."""
    out = {}
    for o in conn.execute(
            "SELECT driver_id, product, quantity, actual_quantity FROM orders "
            "WHERE status='הושלם' AND driver_id IS NOT NULL AND order_date>=? AND order_date<=?",
            (date_from, date_to)):
        out.setdefault(o["driver_id"], _empty())[norm_product(o["product"])] += delivered_qty(o)
    return out


def _truck_deliveries(conn, date_from: str, date_to: str = "9999-12-31") -> dict:
    """{truck_id: {product: liters}} — אספקות הנהג הקבוע של כל משאית."""
    trucks, out = _driver_trucks(conn), {}
    for did, by_p in _deliveries(conn, date_from, date_to).items():
        tid = trucks.get(did)
        if tid is None:
            continue
        t = out.setdefault(tid, _empty())
        for p, q in by_p.items():
            t[p] += q
    return out


def balances(conn) -> dict:
    """{"trucks": {truck_id: {product: qty}}, "tanks": {tank_id: {product: qty}}}"""
    mov = _movement_balances(conn)
    trucks, tanks = {}, {}
    for (kind, pid), b in mov.items():
        (trucks if kind == "truck" else tanks)[pid] = b
    for tid, d in _truck_deliveries(conn, _start(conn)).items():
        t = trucks.setdefault(tid, _empty())
        for p, q in d.items():
            t[p] -= q
    return {"trucks": trucks, "tanks": tanks}


def truck_stock(conn, truck_id: int) -> dict:
    return balances(conn)["trucks"].get(truck_id, _empty())


def archive_deliveries(conn, before: str):
    """לפני שהניקוי מוחק הזמנות ישנות: האספקות שלהן נשמרות כתנועה מסכמת, כדי שהמלאי לא יקפוץ."""
    start = _start(conn)
    if before <= start:
        return
    for tid, by_p in _truck_deliveries(conn, start, before_minus(before)).items():
        for p, q in by_p.items():
            if q:
                conn.execute(
                    "INSERT INTO fuel_movements (moved_at, product, quantity, src_type, src_id, dst_type, note, reported_by) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (f"{before} 00:00:00", p, q, "truck", tid, "customers",
                     f"סיכום אספקות {start} עד {before}", "מערכת"))
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('inventory_start', ?)", (before,))


def before_minus(iso: str) -> str:
    """היום שלפני (טווח סגור עד לפני התאריך)."""
    from datetime import date, timedelta
    return (date.fromisoformat(iso) - timedelta(days=1)).isoformat()


# ── שמות מקומות ──────────────────────────────────────────────────────────────

def _names(conn) -> dict:
    names = {("truck", t["id"]): truck_label(t) if re.search("משאית|מכלית|טנדר", t["name"]) else f"משאית {truck_label(t)}"
             for t in _trucks(conn)}
    names.update({("old_driver", r["id"]): f"נהג {r['name']}" for r in conn.execute("SELECT id, name FROM drivers")})
    names.update({("tank", r["id"]): r["name"] if "מיכל" in r["name"] else f"מיכל {r['name']}"
                  for r in conn.execute("SELECT id, name FROM yard_tanks")})
    return names


def place_label(names: dict, kind: str, pid) -> str:
    if kind in PLACES_WITH_ID or kind == "old_driver":
        return names.get((kind, pid), f"{kind} #{pid}")
    return PLACE_LABEL.get(kind, kind)


def _parse_place(value: str):
    """'truck:3' / 'tank:1' / 'terminal' / 'supplier' → (type, id)"""
    kind, _, pid = str(value or "").partition(":")
    if kind in PLACES_WITH_ID and pid.isdigit():
        return kind, int(pid)
    if kind in ("terminal", "supplier") and not pid:
        return kind, None
    raise HTTPException(status_code=400, detail="מקור או יעד לא תקין")


def _check_place(conn, kind, pid):
    if kind == "truck" and not conn.execute("SELECT 1 FROM fleet_trucks WHERE id=?", (pid,)).fetchone():
        raise HTTPException(status_code=400, detail="משאית לא נמצאה")
    if kind == "tank":
        tank = conn.execute("SELECT * FROM yard_tanks WHERE id=? AND active=1", (pid,)).fetchone()
        if not tank:
            raise HTTPException(status_code=400, detail="מיכל לא נמצא")
        return tank
    return None


def _qty(value) -> float:
    q = parse_qty(value)
    if not (0 < q <= MAX_QTY):
        raise HTTPException(status_code=400, detail="נא להזין כמות בליטרים")
    return round(q, 1)


def _product(conn, value, *places) -> str:
    """המוצר של התנועה. מיכל מגרש מחזיק מוצר אחד — אם המקור/היעד מיכל, המוצר שלו קובע."""
    for kind, pid in places:
        if kind == "tank":
            return norm_product(_check_place(conn, kind, pid)["product"])
    if value not in PRODUCTS:
        raise HTTPException(status_code=400, detail="נא לבחור מוצר")
    return value


def add_movement(conn, src, dst, product, quantity, note="", reported_by="משרד", driver_id=None, moved_at=None,
                 cert_number="") -> int:
    if src == dst:
        raise HTTPException(status_code=400, detail="המקור והיעד זהים")
    for kind, pid in (src, dst):
        _check_place(conn, kind, pid)
    return conn.execute(
        "INSERT INTO fuel_movements (moved_at, product, quantity, src_type, src_id, dst_type, dst_id, note, reported_by, "
        "driver_id, cert_number) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (moved_at or _now(), product, quantity, src[0], src[1], dst[0], dst[1], (note or "")[:200],
         reported_by, driver_id, (cert_number or "").strip()[:40])).lastrowid


def _movement_dict(r, names) -> dict:
    d = dict(r)
    d["src_label"] = place_label(names, r["src_type"], r["src_id"])
    d["dst_label"] = place_label(names, r["dst_type"], r["dst_id"])
    if r["src_type"] == "count" or r["dst_type"] == "count":
        d["kind"] = "ספירה"
    elif r["dst_type"] == "customers":
        d["kind"] = "אספקות"
    elif r["dst_type"] == "truck":
        d["kind"] = "העמסה"
    elif r["src_type"] == "truck" and r["dst_type"] == "tank":
        d["kind"] = "פריקה למיכל"
    elif r["dst_type"] == "tank":
        d["kind"] = "קליטה למיכל"
    else:
        d["kind"] = "העברה"
    return d


def fmt(q: float) -> str:
    return f"{q:,.0f}"


# ── קישור אישי לנהג ──────────────────────────────────────────────────────────

def load_url(driver_id: int) -> str:
    with get_db() as conn:
        conn.execute("UPDATE drivers SET load_token=? WHERE id=? AND COALESCE(load_token,'')=''",
                     (secrets.token_urlsafe(12), driver_id))
        row = conn.execute("SELECT load_token FROM drivers WHERE id=?", (driver_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="נהג לא נמצא")
    return f"{PUBLIC_URL}/order-form/load/{row['load_token']}"


def stock_text(stock: dict) -> str:
    lines = [f"• {p}: *{fmt(q)} ל'*" for p, q in stock.items() if round(q)]
    return "\n".join(lines) if lines else "• אין מלאי רשום"


def driver_load_message(driver_id: int) -> tuple[str, str]:
    """(טקסט, קישור) לתשובת הבוט לנהג שכתב 'העמסה' / 'מלאי'."""
    url = load_url(driver_id)
    with get_db() as conn:
        tid = truck_of_driver(conn, driver_id)
        stock = truck_stock(conn, tid) if tid else None
    if stock is None:
        return ("⚠️ עוד לא שויכה לך משאית במערכת — המשרד צריך לשייך אותך למשאית בניהול צי מכליות.", url)
    return (f"⛽ *המלאי במשאית שלך כרגע:*\n{stock_text(stock)}\n\n"
            "לעדכון העמסה (ממיכל במגרש, ממשאית אחרת או מהמסוף) או פריקה והעברה למשאית אחרת / למיכל — לחץ על הכפתור 👇", url)


def send_load_button(phone: str, driver_id: int, text: str = None) -> bool:
    """כפתור שפותח את קישור ההעמסה של הנהג. אם הכפתור נכשל — נשלח כקישור בטקסט."""
    from whatsapp import _post, send_whatsapp_message
    body, url = driver_load_message(driver_id)
    if text:
        body = text
    ok = _post(phone, {
        "messaging_product": "whatsapp", "to": phone, "type": "interactive",
        "interactive": {"type": "cta_url", "body": {"text": body[:1024]},
                        "action": {"name": "cta_url",
                                   "parameters": {"display_text": "⛽ עדכון העמסה", "url": url}}},
    })
    return ok or send_whatsapp_message(phone, f"{body}\n{url}")


DRIVER_COMMANDS = ("העמסה", "העמסות", "מלאי", "פריקה", "עדכון העמסה", "קישור העמסה")


def admin_summary() -> str:
    with get_db() as conn:
        b = balances(conn)
        trucks = _trucks(conn)
        tanks = conn.execute("SELECT * FROM yard_tanks WHERE active=1 ORDER BY name").fetchall()
    lines = ["⛽ *מלאי כרגע*", "", "*משאיות:*"]
    for t in trucks:
        s = b["trucks"].get(t["id"])
        if not s or not any(round(q) for q in s.values()):
            continue
        lines.append(f"🚛 {truck_label(t)}: " + " · ".join(f"{p} {fmt(q)}" for p, q in s.items() if round(q)))
    if lines[-1] == "*משאיות:*":
        lines.append("אין מלאי רשום")
    if tanks:
        lines += ["", "*מיכלי מגרש:*"]
        for t in tanks:
            q = b["tanks"].get(t["id"], _empty())[norm_product(t["product"])]
            cap = f" מתוך {fmt(t['capacity'])}" if t["capacity"] else ""
            lines.append(f"🛢️ {t['name']} ({norm_product(t['product'])}): {fmt(q)}{cap}")
    return "\n".join(lines)


def _driver_by_token(conn, token: str):
    if not token:
        return None
    return conn.execute("SELECT * FROM drivers WHERE load_token=?", (token,)).fetchone()


@router.get("/order-form/load/{token}", response_class=HTMLResponse)
def driver_load_form(token: str):
    return FileResponse("static/driver_load_form.html",
                        headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@router.get("/order-form/load/{token}/info")
def driver_load_info(token: str):
    with get_db() as conn:
        d = _driver_by_token(conn, token)
        if not d:
            return {"status": "invalid"}
        tid = truck_of_driver(conn, d["id"])
        if not tid:
            return {"status": "no_truck", "name": d["name"]}
        names = _names(conn)
        stock = truck_stock(conn, tid)
        tanks = [{"id": t["id"], "name": t["name"], "product": norm_product(t["product"])}
                 for t in conn.execute("SELECT * FROM yard_tanks WHERE active=1 ORDER BY name")]
        all_trucks = _trucks(conn)
        mine = next(t for t in all_trucks if t["id"] == tid)
        others = [{"id": t["id"], "name": truck_label(t)} for t in all_trucks if t["id"] != tid]
        # נהגים בלי משאית משויכת — מוצגים בקישור כלא זמינים, כדי שיהיה ברור למה אי אפשר לבחור אותם
        assigned = _driver_trucks(conn)
        no_truck = [r["name"] for r in conn.execute("SELECT id, name FROM drivers ORDER BY name")
                    if r["id"] not in assigned and r["id"] != d["id"]]
        today, since = _today(), _since()
        rows = conn.execute(
            "SELECT * FROM fuel_movements WHERE moved_at>=? AND "
            "((src_type='truck' AND src_id=?) OR (dst_type='truck' AND dst_id=?)) ORDER BY moved_at DESC, id DESC",
            (since, tid, tid)).fetchall()
        delivered = _deliveries(conn, today, today).get(d["id"], _empty())
    moves = []
    for r in rows:
        m = _movement_dict(r, names)
        m["can_delete"] = r["reported_by"] == "נהג" and r["driver_id"] == d["id"]
        moves.append(m)
    return {"status": "ok", "name": d["name"], "truck": mine["name"], "truck_id": tid, "products": PRODUCTS,
            "stock": stock, "tanks": tanks, "trucks": others, "no_truck_drivers": no_truck, "today": moves, "delivered_today": delivered,
            "date_today": today, "min_date": since, "back_days": BACK_DAYS}


@router.post("/order-form/load/{token}")
def driver_load_submit(token: str, body: dict = Body(...)):
    action = str(body.get("action") or "")
    with get_db() as conn:
        d = _driver_by_token(conn, token)
        if not d:
            raise HTTPException(status_code=404, detail="הקישור אינו תקף")
        tid = truck_of_driver(conn, d["id"])
        if not tid:
            raise HTTPException(status_code=400, detail="עוד לא שויכה לך משאית — פנה למשרד")
        me = ("truck", tid)
        if action == "load":
            src = _parse_place(body.get("source"))
            if src[0] == "supplier":
                raise HTTPException(status_code=400, detail="מקור לא תקין")
            src, dst = src, me
        elif action == "unload":
            dst = _parse_place(body.get("target"))
            if dst[0] not in ("tank", "truck") or dst == me:
                raise HTTPException(status_code=400, detail="נא לבחור לאן פרקת")
            src = me
        else:
            raise HTTPException(status_code=400, detail="נא לבחור העמסה או פריקה")
        product = _product(conn, body.get("product"), src, dst)
        qty = _qty(body.get("quantity"))
        cert = str(body.get("cert_number") or "").strip()
        if not cert:
            raise HTTPException(status_code=400, detail="נא להזין מספר תעודה")
        moved_at = _driver_moved_at(body.get("date"))
        if src[0] == "truck" and dst[0] == "truck":
            # העברה בין משאיות יכולה להיות מדווחת משני הצדדים — רק פעם אחת נרשמת
            dup = conn.execute(
                "SELECT m.*, d.name AS reporter FROM fuel_movements m LEFT JOIN drivers d ON d.id=m.driver_id "
                "WHERE m.src_type='truck' AND m.src_id=? AND m.dst_type='truck' AND m.dst_id=? AND m.product=? "
                "AND substr(m.moved_at,1,10)=? AND (m.quantity=? OR (m.cert_number<>'' AND m.cert_number=?))",
                (src[1], dst[1], product, moved_at[:10], qty, cert)).fetchone()
            if dup:
                raise HTTPException(status_code=400, detail=(
                    f"ההעברה הזו כבר דווחה ({fmt(dup['quantity'])} ל', תעודה {dup['cert_number'] or '—'}"
                    f"{', על ידי ' + dup['reporter'] if dup['reporter'] else ''}). אין צורך לדווח שוב."))
        mid = add_movement(conn, src, dst, product, qty, str(body.get("note") or "").strip(),
                           reported_by="נהג", driver_id=d["id"], moved_at=moved_at,
                           cert_number=cert)
        stock = truck_stock(conn, tid)
    return {"ok": True, "id": mid, "product": product, "quantity": qty, "stock": stock}


@router.delete("/order-form/load/{token}/{movement_id}")
def driver_load_delete(token: str, movement_id: int):
    """הנהג יכול למחוק רק דיווח שלו מהימים האחרונים (טעות הקלדה)."""
    with get_db() as conn:
        d = _driver_by_token(conn, token)
        if not d:
            raise HTTPException(status_code=404, detail="הקישור אינו תקף")
        n = conn.execute("DELETE FROM fuel_movements WHERE id=? AND reported_by='נהג' AND driver_id=? AND moved_at>=?",
                         (movement_id, d["id"], _since())).rowcount
    if not n:
        raise HTTPException(status_code=400, detail="אפשר למחוק רק דיווח שלך מהימים האחרונים")
    return {"ok": True}


# ── API למשרד ────────────────────────────────────────────────────────────────

@router.get("/api/inventory")
def inventory_overview():
    today = _today()
    with get_db() as conn:
        b = balances(conn)
        trucks = _trucks(conn)
        tanks = conn.execute("SELECT * FROM yard_tanks WHERE active=1 ORDER BY name").fetchall()
        delivered = _truck_deliveries(conn, today, today)
        # נהגים שסיפקו היום בלי משאית משויכת — האספקה שלהם לא יורדת מאף משאית
        assigned = _driver_trucks(conn)
        unassigned = [r["name"] + (f" (מס׳ משאית בלשונית נהגים: {r['truck_number']})" if r["truck_number"] else "")
                      for r in conn.execute("SELECT id, name, truck_number FROM drivers ORDER BY name")
                      if r["id"] not in assigned]
        loaded = {}
        for r in conn.execute("SELECT dst_id, product, quantity FROM fuel_movements "
                              "WHERE dst_type='truck' AND src_type<>'count' AND moved_at>=?", (today,)):
            loaded.setdefault(r["dst_id"], _empty())[norm_product(r["product"])] += r["quantity"]
        last_counts = {(r["t"], r["pid"]): r["at"] for r in conn.execute(
            "SELECT CASE WHEN src_type='count' THEN dst_type ELSE src_type END AS t, "
            "CASE WHEN src_type='count' THEN dst_id ELSE src_id END AS pid, MAX(moved_at) AS at "
            "FROM fuel_movements WHERE src_type='count' OR dst_type='count' GROUP BY t, pid")}
        start = _start(conn)
    return {
        "products": PRODUCTS, "start": start,
        "unassigned_drivers": unassigned,
        "trucks": [{"truck_id": t["id"], "name": t["name"], "plate": t["plate_number"] or "",
                    "driver_id": t["driver_id"], "driver_name": t["driver_name"] or "",
                    "volume": parse_qty(t["tanker_volume"]),
                    "stock": b["trucks"].get(t["id"], _empty()),
                    "loaded_today": loaded.get(t["id"], _empty()),
                    "delivered_today": delivered.get(t["id"], _empty()),
                    "last_count": last_counts.get(("truck", t["id"]), "")} for t in trucks],
        "tanks": [{"id": t["id"], "name": t["name"], "product": norm_product(t["product"]),
                   "capacity": t["capacity"] or 0,
                   "balance": b["tanks"].get(t["id"], _empty())[norm_product(t["product"])],
                   "last_count": last_counts.get(("tank", t["id"]), "")} for t in tanks],
    }


def _day(moved_at: str) -> str:
    return (moved_at or "")[:10]


@router.get("/api/inventory/reconcile")
def reconcile(date_from: str, date_to: str):
    """התאמה לכל משאית ולכל יום: פתיחה + העמסות − אספקות − פריקות/העברות = צפוי.
    ספירה בפועל מראה את הפער (חוסר/עודף) מול מה שהיה צריך להיות."""
    if not (re.fullmatch(r"\d{4}-\d\d-\d\d", date_from or "") and re.fullmatch(r"\d{4}-\d\d-\d\d", date_to or "")):
        raise HTTPException(status_code=400, detail="טווח תאריכים לא תקין")
    with get_db() as conn:
        start = _start(conn)
        truck_names = {t["id"]: truck_label(t) for t in _trucks(conn)}
        driver_truck = _driver_trucks(conn)
        # שורה לכל (משאית, יום, מוצר)
        rows = {}

        def row(did, day, p):
            return rows.setdefault((did, day, p), {"loaded": 0.0, "delivered": 0.0, "out": 0.0,
                                                  "count_diff": 0.0, "orders": 0, "no_qty": 0})

        opening = {}  # (did, p) → מלאי בתחילת הטווח

        def add_open(did, p, q):
            opening[(did, p)] = opening.get((did, p), 0.0) + q

        for r in conn.execute("SELECT * FROM fuel_movements WHERE moved_at<?", (date_to + " 99",)):
            p, q, day = norm_product(r["product"]), r["quantity"], _day(r["moved_at"])
            for side, sign in (("dst", 1), ("src", -1)):
                if r[f"{side}_type"] != "truck":
                    continue
                did = r[f"{side}_id"]
                if day < date_from:
                    add_open(did, p, sign * q)
                    continue
                other = r["src_type"] if side == "dst" else r["dst_type"]
                rr = row(did, day, p)
                if other == "count":
                    rr["count_diff"] += sign * q
                elif sign > 0:
                    rr["loaded"] += q
                elif other == "customers":
                    rr["delivered"] += q
                else:
                    rr["out"] += q
        for o in conn.execute(
                "SELECT driver_id, order_date, product, quantity, actual_quantity FROM orders "
                "WHERE status='הושלם' AND driver_id IS NOT NULL AND order_date>=? AND order_date<=?",
                (start, date_to)):
            p, q, tid = norm_product(o["product"]), delivered_qty(o), driver_truck.get(o["driver_id"])
            if tid is None:
                continue
            if o["order_date"] < date_from:
                add_open(tid, p, -q)
                continue
            rr = row(tid, o["order_date"], p)
            rr["delivered"] += q
            rr["orders"] += 1
            rr["no_qty"] += 0 if parse_qty(o["actual_quantity"]) else 1

    # מעבר יום אחר יום: הסגירה של יום היא הפתיחה של הבא
    result = {}
    for (did, day, p) in sorted(rows, key=lambda k: (k[0], k[2], k[1])):
        rr = rows[(did, day, p)]
        key = (did, p)
        open_q = opening.get(key, 0.0)
        expected = open_q + rr["loaded"] - rr["delivered"] - rr["out"]
        closing = expected + rr["count_diff"]
        opening[key] = closing
        d = result.setdefault(did, {"truck_id": did, "name": truck_names.get(did, f"משאית #{did}"), "days": [],
                                    "totals": {}})
        d["days"].append({"date": day, "product": p, "opening": round(open_q, 1), **{k: round(v, 1) if isinstance(v, float) else v for k, v in rr.items()},
                          "expected": round(expected, 1), "closing": round(closing, 1)})
        t = d["totals"].setdefault(p, {"loaded": 0.0, "delivered": 0.0, "out": 0.0, "shortage": 0.0, "surplus": 0.0,
                                       "orders": 0, "no_qty": 0})
        t["loaded"] += rr["loaded"]; t["delivered"] += rr["delivered"]; t["out"] += rr["out"]
        t["orders"] += rr["orders"]; t["no_qty"] += rr["no_qty"]
        if rr["count_diff"] < 0:
            t["shortage"] += -rr["count_diff"]
        else:
            t["surplus"] += rr["count_diff"]
    for d in result.values():
        for p, t in d["totals"].items():
            t["closing"] = round(opening.get((d["truck_id"], p), 0.0), 1)
            for k in ("loaded", "delivered", "out", "shortage", "surplus"):
                t[k] = round(t[k], 1)
    return sorted(result.values(), key=lambda d: d["name"])


@router.get("/api/inventory/movements")
def list_movements(date_from: str = "", date_to: str = "", truck_id: int = None):
    sql, args = "SELECT * FROM fuel_movements WHERE 1=1", []
    if date_from:
        sql += " AND moved_at>=?"; args.append(date_from)
    if date_to:
        sql += " AND moved_at<?"; args.append(date_to + " 99")
    if truck_id:
        sql += " AND ((src_type='truck' AND src_id=?) OR (dst_type='truck' AND dst_id=?))"; args += [truck_id, truck_id]
    sql += " ORDER BY moved_at DESC, id DESC LIMIT 500"
    with get_db() as conn:
        names = _names(conn)
        return [_movement_dict(r, names) for r in conn.execute(sql, args)]


@router.post("/api/inventory/movements")
def create_movement(body: dict = Body(...)):
    with get_db() as conn:
        src, dst = _parse_place(body.get("source")), _parse_place(body.get("target"))
        if dst[0] in ("terminal", "supplier"):
            raise HTTPException(status_code=400, detail="יעד לא תקין")
        product = _product(conn, body.get("product"), src, dst)
        moved_at = str(body.get("moved_at") or "").replace("T", " ")[:16]
        if moved_at and not re.fullmatch(r"\d{4}-\d\d-\d\d( \d\d:\d\d)?", moved_at):
            raise HTTPException(status_code=400, detail="תאריך לא תקין")
        if len(moved_at) == 10:
            moved_at += " 12:00"
        mid = add_movement(conn, src, dst, product, _qty(body.get("quantity")), str(body.get("note") or "").strip(),
                           moved_at=(moved_at + ":00") if moved_at else None,
                           cert_number=str(body.get("cert_number") or ""))
    return {"ok": True, "id": mid}


@router.delete("/api/inventory/movements/{movement_id}")
def delete_movement(movement_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM fuel_movements WHERE id=?", (movement_id,))
    return {"ok": True}


@router.post("/api/inventory/count")
def record_count(body: dict = Body(...)):
    """ספירת מלאי: המדוד מחליף את המחושב, ההפרש נרשם כתנועת תיקון."""
    with get_db() as conn:
        place = _parse_place(body.get("target"))
        if place[0] not in PLACES_WITH_ID:
            raise HTTPException(status_code=400, detail="נא לבחור משאית או מיכל")
        product = _product(conn, body.get("product"), place)
        measured = parse_qty(body.get("measured"))
        if not (0 <= measured <= 200000) or str(body.get("measured") or "").strip() == "":
            raise HTTPException(status_code=400, detail="נא להזין את הכמות שנמדדה")
        b = balances(conn)["trucks" if place[0] == "truck" else "tanks"].get(place[1], _empty())[product]
        delta = round(measured - b, 1)
        src, dst = (("count", None), place) if delta >= 0 else (place, ("count", None))
        note = f"ספירה: נמדד {fmt(measured)}, במערכת היה {fmt(b)}"
        extra = str(body.get("note") or "").strip()
        conn.execute(
            "INSERT INTO fuel_movements (moved_at, product, quantity, src_type, src_id, dst_type, dst_id, note, reported_by) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (_now(), product, abs(delta), src[0], src[1], dst[0], dst[1], (note + (f" — {extra}" if extra else ""))[:200], "משרד"))
    return {"ok": True, "before": b, "measured": measured, "delta": delta}


@router.get("/api/yard-tanks")
def list_tanks():
    with get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM yard_tanks WHERE active=1 ORDER BY name")]


@router.post("/api/yard-tanks")
def create_tank(body: dict = Body(...)):
    name = str(body.get("name") or "").strip()[:60]
    product = body.get("product")
    if not name:
        raise HTTPException(status_code=400, detail="נא לתת שם למיכל")
    if product not in PRODUCTS:
        raise HTTPException(status_code=400, detail="נא לבחור מוצר")
    with get_db() as conn:
        tid = conn.execute("INSERT INTO yard_tanks (name, product, capacity) VALUES (?,?,?)",
                           (name, product, parse_qty(body.get("capacity")))).lastrowid
    return {"ok": True, "id": tid}


@router.put("/api/yard-tanks/{tank_id}")
def update_tank(tank_id: int, body: dict = Body(...)):
    name = str(body.get("name") or "").strip()[:60]
    if not name:
        raise HTTPException(status_code=400, detail="נא לתת שם למיכל")
    with get_db() as conn:
        conn.execute("UPDATE yard_tanks SET name=?, capacity=? WHERE id=?",
                     (name, parse_qty(body.get("capacity")), tank_id))
    return {"ok": True}


@router.delete("/api/yard-tanks/{tank_id}")
def delete_tank(tank_id: int):
    # מחיקה רכה: התנועות הישנות נשארות בהיסטוריה
    with get_db() as conn:
        conn.execute("UPDATE yard_tanks SET active=0 WHERE id=?", (tank_id,))
    return {"ok": True}


@router.get("/api/drivers/{driver_id}/load-link")
def get_load_link(driver_id: int):
    url = load_url(driver_id)
    with get_db() as conn:
        name = conn.execute("SELECT name FROM drivers WHERE id=?", (driver_id,)).fetchone()["name"]
    return {"url": url, "text": f"שלום {name},\nזה הקישור האישי שלך לעדכון העמסות ופריקות:\n{url}\n"
                                "שמור אותו — אפשר גם לכתוב *העמסה* לבוט ולקבל אותו."}


@router.post("/api/drivers/{driver_id}/load-link/send")
def send_load_link(driver_id: int):
    with get_db() as conn:
        d = conn.execute("SELECT * FROM drivers WHERE id=?", (driver_id,)).fetchone()
    if not d:
        raise HTTPException(status_code=404, detail="נהג לא נמצא")
    phone = "".join(ch for ch in (d["personal_phone"] or d["phone"] or "") if ch.isdigit())
    if phone.startswith("9720"):
        phone = "972" + phone[4:]
    elif phone.startswith("0"):
        phone = "972" + phone[1:]
    if not phone:
        raise HTTPException(status_code=400, detail="לנהג אין טלפון")
    ok = send_load_button(phone, driver_id)
    return {"ok": ok}

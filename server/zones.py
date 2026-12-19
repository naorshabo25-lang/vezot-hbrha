"""חלוקת ירושלים לאזורים ושיבוץ נהג לפי אזור.

כל כתובת מזוהה לפי שם שכונה/יישוב שמופיע בה. נהג משרת אזור אם שם האזור מופיע
בשדה "אזור" שלו (אפשר כמה אזורים, מופרדים בפסיק).
כל עוד אף נהג לא משויך לאזורי ירושלים, השיבוץ עובד כמו קודם (לפי אזור הלקוח).
"""
import json
import re

ZONES = ("ירושלים צפון", "ירושלים מערב", "ירושלים דרום")

DEFAULT_NEIGHBORHOODS = {
    "ירושלים צפון": [
        "עטרות", "פסגת זאב", "נווה יעקב", "רמות", "רמת שלמה", "הר חוצבים", "סנהדריה", "רמת אשכול",
        "הגבעה הצרפתית", "גבעה צרפתית", "גבעת המבתר", "הר הצופים", "מעלות דפנה", "שמואל הנביא",
        "בית חנינא", "שועפט", "גבעת זאב", "מעלה אדומים", "מישור אדומים",
    ],
    "ירושלים מערב": [
        "גבעת שאול", "הר נוף", "קרית משה", "קריית משה", "רוממה", "מקור ברוך", "מרכז העיר", "בית הכרם",
        "קרית היובל", "קריית היובל", "עין כרם", "נחלאות", "רחביה", "גבעת רם", "בית וגן", "בית הדפוס",
        "גבעת מרדכי", "קרית מנחם", "קריית מנחם", "מבשרת", "מבשרת ציון", "מוצא",
    ],
    "ירושלים דרום": [
        "תלפיות", "ארנונה", "מלחה", "גילה", "הר חומה", "גוננים", "קטמונים", "קטמון", "בקעה", "רמת רחל",
        "גבעת המטוס", "פת", "בית צפפא", "ארמון הנציב", "צור באהר", "גוש עציון", "אפרת", "אלון שבות",
        "ביתר עילית",
    ],
}

_JERUSALEM_WORDS = ("ירושלים", "י-ם", 'י"ם')
_SETTINGS_KEY = "jerusalem_zones"


def _norm(text: str) -> str:
    text = (text or "").replace("״", '"').replace("׳", "'").replace("־", "-")
    return " ".join(text.split())


def get_neighborhoods(conn) -> dict:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (_SETTINGS_KEY,)).fetchone()
    if row:
        try:
            saved = json.loads(row["value"])
            return {z: [n for n in saved.get(z, []) if n.strip()] for z in ZONES}
        except (ValueError, AttributeError):
            pass
    return {z: list(DEFAULT_NEIGHBORHOODS[z]) for z in ZONES}


def set_neighborhoods(conn, data: dict):
    clean = {z: sorted({_norm(n) for n in data.get(z, []) if _norm(n)}) for z in ZONES}
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                 (_SETTINGS_KEY, json.dumps(clean, ensure_ascii=False)))


def _contains(text: str, word: str) -> bool:
    # מילה שלמה, עם אות שימוש אופציונלית לפניה ("ברמות", "לגילה")
    return re.search(rf"(?<![א-ת])[בלמהו]?{re.escape(word)}(?![א-ת])", text) is not None


def zone_of(conn, *texts) -> str | None:
    """האזור לפי הטקסטים לפי הסדר שהתקבלו (כתובת קודם, ואז אזור הלקוח).
    בכל טקסט: שם אזור מפורש ("ירושלים צפון") או שם שכונה/יישוב."""
    hoods = get_neighborhoods(conn)
    # שכונה ארוכה קודם, כדי ש"מבשרת ציון" לא ייתפס כשם קצר יותר
    names = sorted(((z, _norm(n)) for z in ZONES for n in hoods[z]), key=lambda x: -len(x[1]))
    for t in (_norm(t) for t in texts if t):
        for z in ZONES:
            if z in t:
                return z
        for z, name in names:
            if _contains(t, name):
                return z
    return None


def is_jerusalem(*texts) -> bool:
    return any(_contains(_norm(t), w) for t in texts if t for w in _JERUSALEM_WORDS)


def driver_areas(driver) -> list:
    return [a.strip() for a in (driver["area"] or "").split(",") if a.strip()]


def zoning_active(drivers) -> bool:
    return any(z in driver_areas(d) for d in drivers for z in ZONES)


def _tanker(d) -> int:
    try:
        return int("".join(ch for ch in (d["tanker_volume"] or "") if ch.isdigit()) or 0)
    except (KeyError, IndexError):
        return 0


def _qty_lower(quantity: str) -> int:
    digits = re.findall(r"\d[\d,]*", str(quantity or ""))
    return int(digits[0].replace(",", "")) if digits else 0


def pick_driver(conn, area: str = "", address: str = "", quantity=None):
    """הנהג להזמנה לפי אזור וכתובת. מחזיר None כשצריך לשבץ ידנית."""
    drivers = conn.execute("SELECT * FROM drivers ORDER BY id").fetchall()
    area = (area or "").strip()
    active = zoning_active(drivers)
    zone = zone_of(conn, address, area) if active else None
    if zone:
        # נהג ייעודי לאזור קודם לנהג שמשרת כמה אזורים (למשל נהג מסוף שרשום בכולם)
        candidates = sorted((d for d in drivers if zone in driver_areas(d)),
                            key=lambda d: sum(z in driver_areas(d) for z in ZONES))
    elif active and is_jerusalem(area, address):
        return None  # ירושלים בלי שכונה מזוהה: שיבוץ ידני
    else:
        # כמו קודם: נהג שהאזור שלו כולל את אזור הלקוח ("ירושלים" ↔ "ירושלים והסביבה")
        candidates = [d for d in drivers if area and any(area in a for a in driver_areas(d))]
        if not candidates and quantity is not None:
            candidates = list(drivers)  # כמו קודם בבוט: אם אין נהג לאזור, כל הנהגים
    if not candidates:
        return None
    if quantity is None:
        return candidates[0]
    qty = _qty_lower(quantity)
    # כלל קיים: הזמנה גדולה בירושלים → ישראל מזרחי, אם הוא משרת את האזור
    if qty >= 400 and (zone or "ירושלים" in area):
        israel = next((d for d in candidates if "ישראל מזרחי" in d["name"]), None)
        if israel:
            return israel
    fitting = [d for d in candidates if _tanker(d) >= qty]
    return min(fitting, key=_tanker) if fitting else max(candidates, key=_tanker)


def keep_previous_driver(conn, driver_id, area: str = "", address: str = "") -> bool:
    """הזמנה חוזרת יורשת את הנהג הקודם, אלא אם החלוקה לאזורים שייכה את הכתובת לאזור אחר."""
    if not driver_id:
        return False
    drivers = conn.execute("SELECT * FROM drivers ORDER BY id").fetchall()
    prev = next((d for d in drivers if d["id"] == driver_id), None)
    if not prev:
        return False
    if not zoning_active(drivers):
        return True
    zone = zone_of(conn, address, area)
    if zone:
        return zone in driver_areas(prev)
    return not is_jerusalem(area, address)


def unresolved_customers(conn) -> list:
    """לקוחות בירושלים שהכתובת שלהם לא שויכה לאף אזור, כדי לתקן ידנית."""
    rows = conn.execute("SELECT id, name, area, site_address, customer_type FROM customers WHERE active=1").fetchall()
    return [dict(r) for r in rows
            if is_jerusalem(r["area"], r["site_address"]) and not zone_of(conn, r["site_address"], r["area"])]

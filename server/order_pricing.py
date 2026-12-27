"""מחיר להזמנה וסיכום ללקוח: המנהל כותב לבוט "מחיר 12 7.40" (מחיר לליטר כולל מע"מ),
המחיר נשמר בהזמנה, וללקוח נשלח סיכום בתבנית order_summary. כל עוד התבנית לא מאושרת,
הסיכום נשלח למנהל להעברה ידנית."""
import re
from datetime import datetime

from database import get_db

VAT = 0.18
SUMMARY_TEMPLATE = "order_summary"  # תבנית Utility בעברית עם 4 משתנים, ראה summary_params
_DAYS = ("שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון")
_NUM = r"₪?\s*(\d+(?:[.,]\d+)?)\s*(?:₪|ש[\"״]?ח)?"
# "מחיר 12 7.40" / "מחיר: #12 - 7.40 ₪"
_COMMAND = re.compile(r"מחיר\s*[:\-]?\s*(?:להזמנה\s*)?#?(\d+)\s*[-:]?\s+" + _NUM)
# תשובה להתראה: "7.40" / "מחיר 7.40" / "₪7.4"
_REPLY = re.compile(r"(?:מחיר\s*[:\-]?\s*)?" + _NUM)


def _phone(p: str) -> str:
    p = "".join(ch for ch in (p or "") if ch.isdigit())
    if p.startswith("9720"):
        return "972" + p[4:]
    return "972" + p[1:] if p.startswith("0") else p


def _admin_phone() -> str:
    with get_db() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key='admin_phone'").fetchone()
    return _phone(row["value"]) if row else ""


def _liters(quantity: str):
    q = str(quantity or "").replace(",", "").strip()
    return int(q) if q.isdigit() else None


def _money(x: float) -> str:
    return f"{x:,.2f}"


def summary_params(o: dict, price: float) -> list:
    """המשתנים של התבנית: שם, פרטי ההזמנה, מחיר לליטר, סה"כ משוער. בלי שורות חדשות (מגבלת וואטסאפ)."""
    product = o.get("product") or "סולר תחבורה"
    when = ""
    try:
        d = datetime.strptime(o["order_date"], "%Y-%m-%d")
        when = f"ביום {_DAYS[d.weekday()]} {d.day}/{d.month}"
    except (TypeError, ValueError, KeyError):
        pass
    if o.get("delivery_time"):
        when += f" בין {o['delivery_time']}"
    details = f"{product}, {o['quantity']} ליטר" + (f", {when.strip()}" if when else "") + f", לכתובת {o['site_address']}"
    liters = _liters(o["quantity"])
    total = _money(liters * price) if liters else "לפי הכמות שתסופק"
    return [o["customer_name"], details, _money(price), total]


def summary_text(params: list) -> str:
    name, details, price, total = params
    return (f"שלום {name}, תודה שהזמנתם מוזאת הברכה דלקים 🙏\n\n"
            f"📋 *סיכום ההזמנה*\n{details}\n\n"
            f"💰 מחיר לליטר: {price} ₪ כולל מע״מ\n"
            f"🧾 סה״כ משוער: {total} ₪ (לפי הכמות שתסופק בפועל)\n\n"
            "לשאלות: 02-5094000")


def _order_for_reply(reply_to: str):
    if not reply_to:
        return None
    with get_db() as conn:
        row = conn.execute("SELECT order_id FROM order_alert_messages WHERE wamid=?", (reply_to,)).fetchone()
    return row["order_id"] if row else None


def handle_price_command(message: str, reply_to: str = ""):
    """מחזיר תשובה למנהל, או None אם ההודעה אינה פקודת מחיר.
    reply_to: מזהה ההודעה שהמנהל השיב עליה (התראת הזמנה חדשה)."""
    from whatsapp import send_template_message, send_whatsapp_message
    message = message.strip()
    m = _COMMAND.fullmatch(message)
    replied = _order_for_reply(reply_to)
    if m:
        order_id, price = int(m.group(1)), float(m.group(2).replace(",", "."))
    elif replied and (r := _REPLY.fullmatch(message)):
        order_id, price = replied, float(r.group(1).replace(",", "."))
    elif re.fullmatch(r"מחיר\s*[:\-]?\s*" + _NUM, message):
        return ("לא ידעתי לאיזו הזמנה המחיר שייך. השב (לחיצה ארוכה ← השב) על התראת ההזמנה עם המחיר,"
                " או כתוב *מחיר <מספר הזמנה> <מחיר>*, למשל *מחיר 12 7.40*")
    else:
        return None
    if price <= 0 or price > 100:
        return "⚠️ המחיר צריך להיות מחיר לליטר כולל מע״מ, למשל: *מחיר 12 7.40*"
    with get_db() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not row:
            return f"לא מצאתי הזמנה מספר {order_id}."
        o = dict(row)
        if o.get("customer_id"):
            c = conn.execute("SELECT customer_type FROM customers WHERE id=?", (o["customer_id"],)).fetchone()
            if c and c["customer_type"] != "חורף":
                return f"הזמנה #{order_id} שייכת ללקוח קבוע ({o['customer_name']}). מחיר וסיכום נשלחים רק ללקוחות מזדמנים."
        liters = _liters(o["quantity"])
        before_vat = round(price / (1 + VAT), 4)
        # בטבלת ההזמנות המחיר נשמר לפני מע"מ, כמו בפאנל התשלום
        conn.execute("UPDATE orders SET price_per_liter=?, price_before_vat=?, driver_price=? WHERE id=?",
                     (before_vat, round(before_vat * liters, 2) if liters else 0, f"{price:.2f}", order_id))
    to = _phone(o.get("contact_phone"))
    if not to:
        return f"✅ המחיר נשמר להזמנה #{order_id}, אבל אין טלפון ללקוח — הסיכום לא נשלח."
    params = summary_params(o, price)
    total = f" · סה״כ משוער {params[3]} ₪" if liters else ""
    if send_template_message(to, SUMMARY_TEMPLATE, params):
        return f"✅ המחיר נשמר והסיכום נשלח ללקוח {o['customer_name']} ({params[2]} ₪ לליטר{total})"
    # עד שתבנית order_summary תאושר ב-Meta: הסיכום חוזר למנהל, והוא מעביר אותו ללקוח
    local = "0" + to[3:] if to.startswith("972") else to
    send_whatsapp_message(_admin_phone(), summary_text(params))
    return (f"✅ המחיר נשמר להזמנה #{order_id} ({params[2]} ₪ לליטר{total}).\n"
            f"👆 הסיכום ללקוח נמצא בהודעה הקודמת — העבר אותו ל{o['customer_name']} ({local}).")

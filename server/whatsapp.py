import os
import threading
import requests
from datetime import datetime, timezone, timedelta

_TZ = timezone(timedelta(hours=3))  # Israel Standard Time (UTC+3)


def time_greeting() -> str:
    hour = datetime.now(_TZ).hour
    if 5 <= hour < 12:
        return "בוקר טוב"
    if 12 <= hour < 17:
        return "צהריים טובים"
    if 17 <= hour < 21:
        return "ערב טוב"
    return "לילה טוב"


_sent = threading.local()


def last_message_id() -> str:
    """מזהה ההודעה האחרונה ששלח ה-thread הנוכחי (לזיהוי תשובות עם "השב")."""
    return getattr(_sent, "message_id", "")


def _post(to_phone: str, payload: dict) -> bool:
    _sent.message_id = ""
    access_token    = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
    if not access_token or not phone_number_id:
        print("[WhatsApp] חסר WHATSAPP_ACCESS_TOKEN או WHATSAPP_PHONE_NUMBER_ID ב-.env")
        return False
    api_url = f"https://graph.facebook.com/v25.0/{phone_number_id}/messages"
    try:
        resp = requests.post(
            api_url,
            headers={"Authorization": f"Bearer {access_token}"},
            json=payload,
            timeout=10,
        )
        if not resp.ok:
            print(f"[WhatsApp] שגיאה {resp.status_code}: {resp.text}")
            return False
        try:
            data = resp.json()
            msg_ids = [m.get("id") for m in data.get("messages", [])]
            _sent.message_id = msg_ids[0] if msg_ids else ""
            errors  = data.get("errors", [])
            print(f"[WhatsApp] נשלח ל-{to_phone} | message_ids={msg_ids} | errors={errors}")
        except Exception:
            pass
        return True
    except Exception as e:
        print(f"[WhatsApp] שגיאה בשליחה ל-{to_phone}: {e}")
        return False


def send_whatsapp_message(to_phone: str, text: str) -> bool:
    to_phone = to_phone.replace("whatsapp:", "")
    return _post(to_phone, {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "text",
        "text": {"body": text},
    })


def send_template_message(to_phone: str, template_name: str, params: list, language: str = "he") -> bool:
    to_phone = to_phone.replace("whatsapp:", "")
    return _post(to_phone, {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language},
            "components": [{
                "type": "body",
                "parameters": [{"type": "text", "text": str(p)[:1000]} for p in params],
            }],
        },
    })


def send_whatsapp_document(to_phone: str, file_path: str, caption: str = "") -> bool:
    to_phone = to_phone.replace("whatsapp:", "")
    access_token = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
    if not access_token or not phone_number_id:
        print("[WhatsApp] חסר WHATSAPP_ACCESS_TOKEN או WHATSAPP_PHONE_NUMBER_ID ב-.env")
        return False

    api_root = f"https://graph.facebook.com/v25.0/{phone_number_id}"
    try:
        with open(file_path, "rb") as document_file:
            upload = requests.post(
                f"{api_root}/media",
                headers={"Authorization": f"Bearer {access_token}"},
                data={"messaging_product": "whatsapp", "type": "application/pdf"},
                files={
                    "file": (
                        os.path.basename(file_path),
                        document_file,
                        "application/pdf",
                    )
                },
                timeout=30,
            )
        if not upload.ok:
            print(f"[WhatsApp] העלאת PDF נכשלה {upload.status_code}: {upload.text}")
            return False
        media_id = upload.json().get("id")
        if not media_id:
            print("[WhatsApp] העלאת PDF הצליחה ללא מזהה מדיה בתשובה")
            return False
        payload = {
            "messaging_product": "whatsapp",
            "to": to_phone,
            "type": "document",
            "document": {
                "id": media_id,
                "filename": os.path.basename(file_path),
            },
        }
        if caption:
            payload["document"]["caption"] = caption
        return _post(to_phone, payload)
    except (OSError, requests.RequestException, ValueError) as exc:
        print(f"[WhatsApp] שליחת PDF נכשלה ל-{to_phone}: {exc}")
        return False


def send_quantity_list(to_phone: str) -> bool:
    return _post(to_phone, {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": "מה כמות הליטרים שתרצה להזמין?"},
            "action": {
                "button": "בחר כמות",
                "sections": [{
                    "title": "כמויות סולר",
                    "rows": [
                        {"id": "qty_0_100",     "title": "0–100 ליטר"},
                        {"id": "qty_100_400",   "title": "100–400 ליטר"},
                        {"id": "qty_400_1000",  "title": "400–1,000 ליטר"},
                        {"id": "qty_1000_2000", "title": "1,000–2,000 ליטר"},
                    ],
                }],
            },
        },
    })


def send_area_list(to_phone: str) -> bool:
    return _post(to_phone, {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": "באיזה אזור תרצה את האספקה?"},
            "action": {
                "button": "בחר אזור",
                "sections": [{
                    "title": "אזורי חלוקה",
                    "rows": [
                        {"id": "area_jerusalem",    "title": "ירושלים והסביבה"},
                        {"id": "area_modiin",       "title": "מודיעין"},
                        {"id": "area_maale_adumim", "title": "מעלה אדומים"},
                        {"id": "area_beit_shemesh", "title": "בית שמש"},
                        {"id": "area_other",        "title": "אחר"},
                    ],
                }],
            },
        },
    })


def send_time_list(to_phone: str) -> bool:
    return _post(to_phone, {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": "באיזו שעה תרצה את האספקה?"},
            "action": {
                "button": "בחר שעה",
                "sections": [{
                    "title": "שעות אספקה",
                    "rows": [
                        {"id": "time_07_09", "title": "07:00–09:00"},
                        {"id": "time_09_11", "title": "09:00–11:00"},
                        {"id": "time_11_13", "title": "11:00–13:00"},
                        {"id": "time_13_15", "title": "13:00–15:00"},
                    ],
                }],
            },
        },
    })


def send_date_list(to_phone: str) -> bool:
    from datetime import date, timedelta
    DAYS_HE = ['ראשון', 'שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שבת']
    rows = [{"id": "date_immediate", "title": "⚡ מיידי — עד 3 שעות"}]
    for i in range(1, 4):
        d = date.today() + timedelta(days=i)
        label = f"מחר — {d.day}/{d.month}" if i == 1 else f"יום {DAYS_HE[d.isoweekday() % 7]} — {d.day}/{d.month}"
        rows.append({"id": f"date_{d.isoformat()}", "title": label})
    return _post(to_phone, {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": "כן ודאי! לאיזה תאריך תרצה את האספקה?"},
            "action": {
                "button": "בחר תאריך",
                "sections": [{"title": "תאריכי אספקה", "rows": rows}],
            },
        },
    })


def send_site_list(to_phone: str, sites: list) -> bool:
    rows = [
        {
            "id": f"site_{s['id']}",
            "title": s["name"][:24],
            "description": f"{s['city']}, {s['address']}"[:72],
        }
        for s in sites[:9]
    ]
    rows.append({"id": "site_other", "title": "כתובת אחרת..."})
    return _post(to_phone, {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": "לאיזה אתר תרצה את האספקה?"},
            "action": {
                "button": "בחר אתר",
                "sections": [{"title": "אתרי אספקה", "rows": rows}],
            },
        },
    })


def send_contact_buttons(to_phone: str) -> bool:
    return _post(to_phone, {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": "מי איש הקשר באתר? 👤"},
            "action": {"buttons": [
                {"type": "reply", "reply": {"id": "contact_self",  "title": "אני"}},
                {"type": "reply", "reply": {"id": "contact_other", "title": "אחר"}},
            ]},
        },
    })


def order_product(order: dict) -> str:
    return order.get("product") or "סולר תחבורה"


def order_price_tag(order: dict) -> str:
    """מחיר ללקוח מזדמן, כפי שהנהג רואה אותו (ריק אם לא נקבע)."""
    p = order.get("driver_price")
    return f"{p} ₪ לליטר כולל מע״מ" if p else ""


def order_details(order: dict, idx: int = None, total: int = None) -> str:
    """פרטי ההזמנה כפי שהנהג מקבל אותם."""
    o = order
    contact_str = ""
    if o.get('contact_name'):
        contact_str += f"\n👤 איש קשר: {o['contact_name']}"
    if o.get('contact_phone'):
        contact_str += f"\n📞 טלפון: {o['contact_phone']}"
    num_str = f"[{idx}/{total}] " if idx is not None else ""
    extras_str = f"\n➕ {o['extras']}" if o.get('extras') else ""

    return (
        f"📦 {num_str}הזמנה #{o['id']}\n"
        f"👥 לקוח: {o['customer_name']}\n"
        f"📍 כתובת: {o['site_address']}"
        f"{contact_str}\n"
        f"🛢️ מוצר: {order_product(o)}\n"
        f"⛽ כמות: {o['quantity']} ליטר"
        + (f"\n💰 מחיר: {order_price_tag(o)}" if order_price_tag(o) else "")
        + f"{extras_str}\n"
        f"🕐 שעה: {o.get('delivery_time') or '—'}"
    )


def send_schedule_copy(to_phone: str, by_driver: dict, date_label: str) -> bool:
    """שולח למנהל העתק של הזמנות הנהגים, הודעה לכל נהג, בלי כפתורים — להעברה לנהג."""
    limit = 3800  # וואטסאפ מגביל הודעת טקסט ל-4096 תווים
    all_ok = True
    for driver_name, orders in by_driver.items():
        header = f"🚛 *{driver_name}* — {date_label} ({len(orders)} הזמנות)"
        text = header
        for i, o in enumerate(orders, 1):
            part = order_details(o, i, len(orders))
            if len(text) + len(part) + 2 > limit and text != header:
                all_ok = send_whatsapp_message(to_phone, text) and all_ok
                text = f"{header} — המשך"
            text += f"\n\n{part}"
        all_ok = send_whatsapp_message(to_phone, text) and all_ok
    return all_ok


def send_order_card(to_phone: str, order: dict, idx: int = None, total: int = None) -> bool:
    """שולח פרטי הזמנה עם כפתור ביצוע לנהג."""
    o = order
    body = order_details(o, idx, total)
    return _post(to_phone, {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": f"done_{o['id']}",   "title": "✅ ביצוע"}},
                    {"type": "reply", "reply": {"id": f"cancel_{o['id']}", "title": "❌ בוטלה"}},
                ]
            },
        },
    })


def download_whatsapp_media(media_id: str):
    """Returns (bytes, mime_type) or raises"""
    access_token = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
    resp = requests.get(
        f"https://graph.facebook.com/v25.0/{media_id}",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    media_url = data["url"]
    mime_type = data.get("mime_type", "application/octet-stream")
    resp2 = requests.get(media_url, headers={"Authorization": f"Bearer {access_token}"}, timeout=30)
    resp2.raise_for_status()
    return resp2.content, mime_type


def send_order_confirmation_card(to_phone: str, info: dict) -> bool:
    qty   = info.get("quantity") or "?"
    addr  = info.get("address") or "לא זוהה"
    cname = info.get("contact_name") or ""
    cphone = info.get("contact_phone") or ""
    raw_date = info.get("delivery_date")
    if raw_date:
        try:
            from datetime import datetime as _dt
            d = _dt.strptime(raw_date, "%Y-%m-%d")
            date_str = f"{d.day}/{d.month}/{d.year}"
        except Exception:
            date_str = raw_date
    else:
        date_str = "לא זוהה"

    body = f"📋 *פרטי ההזמנה שחולצו:*\n\n🛢️ כמות: {qty} ליטר\n📅 תאריך: {date_str}\n📍 כתובת: {addr}"
    if cname:  body += f"\n👤 {cname}"
    if cphone: body += f"\n📞 {cphone}"
    body += "\n\nהאם לאשר את ההזמנה?"

    return _post(to_phone, {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body},
            "action": {"buttons": [
                {"type": "reply", "reply": {"id": "confirm_order", "title": "✅ אשר הזמנה"}},
                {"type": "reply", "reply": {"id": "cancel_order",  "title": "❌ בטל"}},
            ]},
        },
    })


def send_daily_question(phone: str, customer_name: str, template: str) -> bool:
    text = template.replace("{name}", customer_name)
    return send_whatsapp_message(phone, text)

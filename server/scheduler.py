import os
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from database import get_db
from whatsapp import send_daily_question, send_whatsapp_message, send_order_card, order_product, time_greeting

scheduler = BackgroundScheduler(timezone="Asia/Jerusalem")


def send_daily_messages():
    from datetime import date as _dt
    with get_db() as conn:
        settings  = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings").fetchall()}
        template  = settings.get("message_template", "{greeting} {name}, האם תצטרך הזמנת דלק סולר למחר?")
        customers = conn.execute("SELECT * FROM customers WHERE active = 1").fetchall()
        contacts  = conn.execute(
            "SELECT cc.phone, cc.name, c.name as customer_name FROM customer_contacts cc "
            "JOIN customers c ON c.id = cc.customer_id WHERE cc.active=1 AND c.active=1"
        ).fetchall()
    # בדוק אם היום הוא יום שליחה מורשה (ישראלי: ראשון=0...שבת=6)
    allowed_days_str = settings.get("message_days", "0,1,2,3,4")
    allowed_days = [int(d) for d in allowed_days_str.split(",") if d.strip()]
    today_isoweekday = _dt.today().isoweekday()  # Mon=1...Sun=7
    today_il = today_isoweekday % 7              # ראשון=0...שבת=6
    if today_il not in allowed_days:
        print(f"[Scheduler] היום ({today_il}) אינו יום שליחה — מדלג")
        return
    print("[Scheduler] שולח הודעות יומיות ללקוחות...")
    greeting = time_greeting()
    resolved_template = template.replace("{greeting}", greeting)
    for customer in customers:
        send_daily_question(customer["phone"], customer["name"], resolved_template)
        print(f"[Scheduler] נשלחה הודעה ל{customer['name']} ({customer['phone']})")
    for contact in contacts:
        send_daily_question(contact["phone"], contact["name"], resolved_template)
        print(f"[Scheduler] נשלחה הודעה לאיש קשר {contact['name']} ({contact['phone']}) של {contact['customer_name']}")


def materialize_tomorrow():
    from datetime import date as dt, timedelta
    from recurring import materialize_recurring_orders
    target_date = (dt.today() + timedelta(days=1)).isoformat()
    created = materialize_recurring_orders(target_date)
    print(f"[Scheduler] נוצרו {created} הזמנות קבועות ל-{target_date}")


def send_admin_schedule():
    from datetime import date as dt, timedelta
    print("[Scheduler] *** send_admin_schedule הופעל ***")
    try:
        with get_db() as conn:
            settings    = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings").fetchall()}
            admin_phone = settings.get("admin_phone", "").strip().replace(" ", "").replace("-", "")
            if not admin_phone:
                print("[Scheduler] לא הוגדר טלפון מנהל — מדלג")
                return
            if admin_phone.startswith("0"):
                admin_phone = "972" + admin_phone[1:]
            target_date = (dt.today() + timedelta(days=1)).isoformat()
            print(f"[Scheduler] טלפון מנהל: {admin_phone} | תאריך יעד: {target_date}")
            orders = conn.execute("""
                SELECT o.*, d.name as driver_name, d.phone as driver_phone,
                       d.personal_phone as driver_personal_phone
                FROM orders o LEFT JOIN drivers d ON o.driver_id = d.id
                WHERE o.order_date = ?
                ORDER BY d.name, o.sort_order, o.delivery_time, o.created_at
            """, (target_date,)).fetchall()

        orders = [dict(o) for o in orders]
        print(f"[Scheduler] נמצאו {len(orders)} הזמנות ל-{target_date}")

        if not orders:
            ok = send_whatsapp_message(admin_phone, f"📋 סידור יומי — {target_date}\n\nאין הזמנות למחר.")
            print(f"[Scheduler] אין הזמנות — נשלחה הודעה למנהל: {'✓' if ok else '✗ נכשל'}")
            return

        by_driver = {}
        for o in orders:
            name = o["driver_name"] or "ללא נהג"
            by_driver.setdefault(name, []).append(o)

        admin_lines = [f"📋 *{target_date}* — {len(orders)} הזמנות\n"]
        for driver_name, driver_orders in by_driver.items():
            admin_lines.append(f"*{driver_name}:*")
            for i, o in enumerate(driver_orders, 1):
                admin_lines.append(f"{i}. {o['customer_name']} — {o['site_address']}")
            admin_lines.append("")
        ok1 = send_whatsapp_message(admin_phone, "\n".join(admin_lines))
        print(f"[Scheduler] הודעת סידור למנהל: {'✓' if ok1 else '✗ נכשל'}")
        ok2 = send_whatsapp_message(admin_phone,
            "↩️ לשליחה לנהגים — השב *אשר*\n(ניתן גם מהדשבורד)"
        )
        print(f"[Scheduler] הודעת אישור למנהל: {'✓' if ok2 else '✗ נכשל'}")
        print(f"[Scheduler] סידור נשלח למנהל — {len(orders)} הזמנות (ממתין לאישור)")
    except Exception as e:
        print(f"[Scheduler] *** שגיאה ב-send_admin_schedule: {e} ***")
        import traceback
        traceback.print_exc()


def _fmt_phone_local(p: str) -> str:
    p = (p or "").strip().replace(" ", "").replace("-", "").lstrip("+")
    if p.startswith("0"):
        p = "972" + p[1:]
    return p


def ask_next_missing_quantity(conn, driver_id: int, phone: str) -> bool:
    """שואל את הנהג על הכמות של הזמנה שסומנה "הושלם" בלי כמות (היום). מחזיר True אם נשאל."""
    import json as _json
    from datetime import date
    row = conn.execute(
        """SELECT * FROM orders WHERE driver_id=? AND order_date=? AND status='הושלם'
           AND COALESCE(actual_quantity,'')='' ORDER BY sort_order, id LIMIT 1""",
        (driver_id, date.today().isoformat())).fetchone()
    if not row:
        return False
    conn.execute(
        "INSERT OR REPLACE INTO conversation_state (phone, step, pending_order_json, updated_at) "
        "VALUES (?, 'driver_awaiting_qty', ?, datetime('now','localtime'))",
        (phone, _json.dumps({"order_id": row["id"]})))
    send_whatsapp_message(phone,
        f"📝 *חסרה כמות*\n\n📦 הזמנה #{row['id']} — *{row['customer_name']}*\n📍 {row['site_address']}\n"
        f"כמות מוזמנת: {row['quantity']} ליטר\n\nכמה ליטרים סופקו בפועל? (הזן מספר)")
    return True


def send_midday_reminders(resend_cards: bool = True):
    """נדנוד לנהגים: הזמנות של היום שלא סומנו, או שסומנו "הושלם" בלי כמות.
    resend_cards: לשלוח שוב את כרטיסי הביצוע (בתזכורת הראשונה); בנדנוד התכוף — הודעה קצרה בלבד."""
    import time as _time
    from datetime import date
    from whatsapp import send_order_card as _soc_rem
    today = date.today().isoformat()
    with get_db() as conn:
        rows = [dict(r) for r in conn.execute("""
            SELECT o.*, d.name as driver_name, d.phone as driver_phone,
                   d.personal_phone as driver_personal_phone
            FROM orders o JOIN drivers d ON o.driver_id = d.id
            WHERE o.order_date = ?
              AND (o.status IS NULL OR o.status NOT IN ('הושלם','בוטל')
                   OR (o.status = 'הושלם' AND COALESCE(o.actual_quantity,'') = ''))
            ORDER BY d.name, o.sort_order, o.delivery_time
        """, (today,)).fetchall()]

    if not rows:
        print("[Scheduler] תזכורת: אין הזמנות פתוחות או בלי כמות היום")
        return

    by_driver: dict = {}
    for o in rows:
        by_driver.setdefault(o["driver_id"], []).append(o)

    for driver_id, orders in by_driver.items():
        phone = _fmt_phone_local(orders[0].get("driver_personal_phone") or "") \
                or _fmt_phone_local(orders[0].get("driver_phone") or "")
        if not phone:
            continue
        open_orders = [o for o in orders if o["status"] != "הושלם"]
        no_qty = [o for o in orders if o["status"] == "הושלם"]
        msg = "⏰ *תזכורת — הזמנות של היום*\n"
        if open_orders:
            msg += f"\n{len(open_orders)} הזמנות שטרם סומנו:\n"
            for i, o in enumerate(open_orders, 1):
                msg += f"{i}. *{o['customer_name']}* — {o['site_address']}\n"
        if no_qty:
            msg += f"\n{len(no_qty)} הזמנות שסומנו בלי כמות שסופקה:\n"
            msg += "".join(f"• *{o['customer_name']}* (#{o['id']})\n" for o in no_qty)
        msg += "\nנא לסמן ביצוע/ביטול ולעדכן כמות 📋"
        if not resend_cards and open_orders:
            msg += "\n(כפתורי הביצוע בהודעות הקודמות, או שלח *סידור*)"
        send_whatsapp_message(phone, msg)
        for i, o in enumerate(open_orders if resend_cards else [], 1):
            _time.sleep(1)  # שומר על סדר הכרטיסים אצל הנהג
            _soc_rem(phone, o, i, len(open_orders))
        if no_qty:
            with get_db() as conn:
                busy = conn.execute("SELECT step FROM conversation_state WHERE phone=?", (phone,)).fetchone()
                if not busy:
                    ask_next_missing_quantity(conn, driver_id, phone)
    print(f"[Scheduler] תזכורת נשלחה ל-{len(by_driver)} נהגים")


def send_end_of_day():
    """בסוף יום — נהגים שלא סגרו הזמנות מקבלים הודעה לפני הסידור מחר."""
    from datetime import date
    today = date.today().isoformat()
    with get_db() as conn:
        pending = [dict(r) for r in conn.execute("""
            SELECT o.*, d.name as driver_name, d.phone as driver_phone,
                   d.personal_phone as driver_personal_phone
            FROM orders o
            LEFT JOIN drivers d ON o.driver_id = d.id
            WHERE o.order_date = ? AND (o.status IS NULL OR o.status NOT IN ('הושלם','בוטל'))
            ORDER BY d.name
        """, (today,)).fetchall()]

    if not pending:
        print("[Scheduler] סגירת יום: כל ההזמנות בוצעו 👍")
        return

    by_driver: dict = {}
    for o in pending:
        dk = o.get("driver_name") or "ללא נהג"
        by_driver.setdefault(dk, []).append(o)

    for driver_name, orders in by_driver.items():
        phone = _fmt_phone_local(orders[0].get("driver_personal_phone") or "") \
                or _fmt_phone_local(orders[0].get("driver_phone") or "")
        if not phone:
            continue
        msg = (
            f"🔴 *סיום יום עבודה*\n\n"
            f"יש לך {len(orders)} הזמנות שלא עודכנו:\n\n"
        )
        for i, o in enumerate(orders, 1):
            msg += f"{i}. {o['customer_name']} — {o['site_address']}\n"
        msg += (
            f"\n*נא לסמן ביצוע/ביטול להזמנות אלו.* 📋"
        )
        send_whatsapp_message(phone, msg)
    print(f"[Scheduler] סגירת יום נשלחה ל-{len(by_driver)} נהגים")


def cleanup_old_orders():
    from datetime import date
    today = date.today()
    y, m = today.year, today.month - 2
    if m < 1:
        m += 12
        y -= 1
    cutoff = date(y, m, 1).isoformat()
    from order_links import remember_sites
    from inventory import archive_deliveries
    with get_db() as conn:
        remember_sites(conn, cutoff)
        archive_deliveries(conn, cutoff)  # האספקות נשמרות כסיכום כדי שמלאי המשאיות לא ישתנה
        deleted = conn.execute("DELETE FROM orders WHERE order_date < ?", (cutoff,)).rowcount
        conn.execute("DELETE FROM recurring_skips WHERE order_date < ?", (cutoff,))
    print(f"[Scheduler] ניקוי: נמחקו {deleted} הזמנות לפני {cutoff}")


def add_monthly_rates_task():
    text = "לעדכן שער בסיס, מס בלו ומרווח אשראי בז״ן להצעות מחיר"
    with get_db() as conn:
        exists = conn.execute(
            "SELECT 1 FROM personal_tasks WHERE description=? AND completed=0", (text,)
        ).fetchone()
        if not exists:
            conn.execute("INSERT INTO personal_tasks (description) VALUES (?)", (text,))


def start_scheduler(hour: int = 14, minute: int = 0,
                    admin_hour: int = None, admin_minute: int = 0,
                    end_of_day_hour: int = 15, end_of_day_minute: int = 0):
    scheduler.add_job(
        send_daily_messages,
        CronTrigger(hour=hour, minute=minute, timezone="Asia/Jerusalem"),
        id="daily_messages", replace_existing=True,
    )
    scheduler.add_job(
        materialize_tomorrow,
        CronTrigger(hour=0, minute=10, timezone="Asia/Jerusalem"),
        id="materialize_tomorrow", replace_existing=True,
    )
    # סידור למנהל — ידני בלבד (כפתור בדשבורד), לא אוטומטי
    # תזכורת רק בסוף יום — רק הזמנות ללא ביצוע/ביטול
    scheduler.add_job(
        send_end_of_day,
        # לא בשישי: שם יש תזכורת אחת ב-12:30 (driver_nag_friday)
        CronTrigger(day_of_week="sat,sun,mon,tue,wed,thu", hour=end_of_day_hour, minute=end_of_day_minute,
                    timezone="Asia/Jerusalem"),
        id="end_of_day", replace_existing=True,
    )
    # נדנוד לנהגים על הזמנות היום שלא נסגרו או בלי כמות. נשלח רק לנהג שיש לו הזמנות באותו יום.
    # א׳–ה׳: 15:00 תזכורת עם הכרטיסים, ומ-16:00 עד 19:50 הודעה קצרה כל 10 דקות. נעצר כשהכול סגור.
    # שישי: תזכורת אחת בלבד ב-12:30, עם הכרטיסים.
    scheduler.add_job(
        send_midday_reminders,
        CronTrigger(day_of_week="sun,mon,tue,wed,thu", hour=15, minute=0, timezone="Asia/Jerusalem"),
        id="driver_nag_first", replace_existing=True, max_instances=1, coalesce=True,
    )
    scheduler.add_job(
        send_midday_reminders, kwargs={"resend_cards": False},
        trigger=CronTrigger(day_of_week="sun,mon,tue,wed,thu", hour="16-19", minute="*/10", timezone="Asia/Jerusalem"),
        id="driver_nag", replace_existing=True, max_instances=1, coalesce=True,
    )
    scheduler.add_job(
        send_midday_reminders,
        CronTrigger(day_of_week="fri", hour=12, minute=30, timezone="Asia/Jerusalem"),
        id="driver_nag_friday", replace_existing=True, max_instances=1, coalesce=True,
    )
    scheduler.add_job(
        cleanup_old_orders,
        CronTrigger(hour=1, minute=0, timezone="Asia/Jerusalem"),
        id="cleanup_old_orders", replace_existing=True,
    )
    from reminders import send_due_reminders
    scheduler.add_job(
        send_due_reminders,
        CronTrigger(minute="*", timezone="Asia/Jerusalem"),
        id="due_reminders", replace_existing=True, max_instances=1, coalesce=True,
    )
    scheduler.add_job(
        add_monthly_rates_task,
        CronTrigger(day=1, hour=7, minute=0, timezone="Asia/Jerusalem"),
        id="monthly_rates_task", replace_existing=True,
    )
    scheduler.start()
    print(f"[Scheduler] הודעות ללקוחות: {hour:02d}:{minute:02d}")
    print(f"[Scheduler] יצירת הזמנות קבועות: 00:10")
    print("[Scheduler] *** סידור למנהל: ידני בלבד (כפתור בדשבורד) ***")
    print(f"[Scheduler] סגירת יום (ביצוע לא מדווח): {end_of_day_hour:02d}:{end_of_day_minute:02d}")
    print("[Scheduler] נדנוד לנהגים: א׳–ה׳ 15:00 ואז כל 10 דקות 16:00–19:50; שישי 12:30")


def reschedule(hour: int, minute: int):
    scheduler.reschedule_job(
        "daily_messages",
        trigger=CronTrigger(hour=hour, minute=minute, timezone="Asia/Jerusalem"),
    )
    print(f"[Scheduler] עודכן — הודעות ללקוחות: {hour:02d}:{minute:02d}")


def reschedule_admin(hour: int, minute: int):
    scheduler.add_job(
        send_admin_schedule,
        CronTrigger(hour=hour, minute=minute, timezone="Asia/Jerusalem"),
        id="admin_schedule", replace_existing=True,
    )
    print(f"[Scheduler] עודכן — סידור למנהל: {hour:02d}:{minute:02d}")


def stop_scheduler():
    scheduler.shutdown()

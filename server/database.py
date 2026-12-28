import sqlite3
from contextlib import contextmanager

DB_PATH = "fuel_orders.db"


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS drivers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                area TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                area TEXT NOT NULL,
                site_address TEXT DEFAULT '',
                contact_name TEXT DEFAULT '',
                contact_phone TEXT DEFAULT '',
                active INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER,
                customer_name TEXT NOT NULL,
                site_address TEXT NOT NULL,
                contact_name TEXT NOT NULL,
                contact_phone TEXT NOT NULL,
                quantity TEXT NOT NULL,
                status TEXT DEFAULT 'ממתין',
                driver_id INTEGER,
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (customer_id) REFERENCES customers(id),
                FOREIGN KEY (driver_id) REFERENCES drivers(id)
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS personal_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                description TEXT NOT NULL,
                completed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                completed_at TEXT DEFAULT NULL
            );

            CREATE TABLE IF NOT EXISTS personal_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS quotes (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                customer      TEXT NOT NULL,
                price         TEXT NOT NULL,
                payment_terms TEXT DEFAULT '',
                file_name     TEXT NOT NULL,
                created_at    TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS personal_quote_sessions (
                phone TEXT PRIMARY KEY,
                step TEXT NOT NULL,
                data_json TEXT NOT NULL,
                updated_at TEXT DEFAULT (datetime('now', 'localtime'))
            );

            INSERT OR IGNORE INTO settings (key, value) VALUES ('daily_hour', '14');
            INSERT OR IGNORE INTO settings (key, value) VALUES ('daily_minute', '0');
            INSERT OR IGNORE INTO settings (key, value) VALUES ('message_template',
                '{greeting} {name}, האם תצטרך הזמנת דלק סולר למחר?');
            INSERT OR IGNORE INTO settings (key, value) VALUES ('message_days', '0,1,2,3,4');
            INSERT OR IGNORE INTO settings (key, value) VALUES ('gmail_user', '');
            INSERT OR IGNORE INTO settings (key, value) VALUES ('gmail_app_password', '');
            INSERT OR IGNORE INTO settings (key, value) VALUES ('app_url', '');
        """)
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS potential_customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone TEXT DEFAULT '',
                area TEXT DEFAULT '',
                site_address TEXT DEFAULT '',
                contact_name TEXT DEFAULT '',
                contact_phone TEXT DEFAULT '',
                email TEXT DEFAULT '',
                active INTEGER DEFAULT 1
            );
        """)
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS conversation_state (
                phone        TEXT PRIMARY KEY,
                step         TEXT NOT NULL,
                customer_id  INTEGER,
                quantity     TEXT,
                city         TEXT,
                address      TEXT,
                order_date   TEXT,
                updated_at   TEXT DEFAULT (datetime('now','localtime'))
            );
        """)
        try:
            conn.execute("ALTER TABLE conversation_state ADD COLUMN order_date TEXT")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE conversation_state ADD COLUMN contact_name TEXT")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE conversation_state ADD COLUMN contact_phone TEXT")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE conversation_state ADD COLUMN pending_order_json TEXT DEFAULT NULL")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE conversation_state ADD COLUMN delivery_time TEXT DEFAULT ''")
        except Exception:
            pass
        for col in ['site_address', 'contact_name', 'contact_phone', 'email',
                    'order_contact_name', 'order_contact_phone', 'phone2',
                    'agent_name', 'customer_type', 'id_number', 'payment_method', 'order_token', 'is_private']:
            try:
                conn.execute(f"ALTER TABLE customers ADD COLUMN {col} TEXT DEFAULT ''")
            except Exception:
                pass
        try:
            conn.execute("ALTER TABLE potential_customers ADD COLUMN notes TEXT DEFAULT ''")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE potential_customers ADD COLUMN category TEXT DEFAULT 'building'")
        except Exception:
            pass
        for col in ['last_msg_id TEXT DEFAULT ""', 'msg_read INTEGER DEFAULT 0']:
            try:
                conn.execute(f"ALTER TABLE customers ADD COLUMN {col}")
            except Exception:
                pass
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS customer_sites (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                name        TEXT NOT NULL,
                city        TEXT NOT NULL,
                address     TEXT NOT NULL,
                active      INTEGER DEFAULT 1,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );
        """)
        try:
            conn.execute("ALTER TABLE orders ADD COLUMN order_date TEXT DEFAULT (date('now', 'localtime'))")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE orders ADD COLUMN delivery_time TEXT DEFAULT ''")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE orders ADD COLUMN extras TEXT DEFAULT ''")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE orders ADD COLUMN sort_order INTEGER DEFAULT 0")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE orders ADD COLUMN actual_quantity TEXT DEFAULT ''")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE orders ADD COLUMN cancel_reason TEXT DEFAULT ''")
        except Exception:
            pass
        for col in [
            'price_before_vat REAL DEFAULT 0',
            'driver_price TEXT DEFAULT ""',
            'closed_by TEXT DEFAULT ""',
            'closed_at TEXT DEFAULT ""',
            'delivery_note TEXT DEFAULT ""',
            'price_per_liter REAL DEFAULT 0',
            'payment_status TEXT DEFAULT "לא שולם"',
            'payment_method TEXT DEFAULT ""',
            'payment_date TEXT DEFAULT ""',
            'payment_notes TEXT DEFAULT ""',
        ]:
            try:
                conn.execute(f"ALTER TABLE orders ADD COLUMN {col}")
            except Exception:
                pass
        for col in ['tanker_volume TEXT DEFAULT ""', 'truck_number TEXT DEFAULT ""',
                    'personal_phone TEXT DEFAULT ""']:
            try:
                conn.execute(f"ALTER TABLE drivers ADD COLUMN {col}")
            except Exception:
                pass
        try:
            conn.execute("ALTER TABLE fleet_trucks ADD COLUMN compartments TEXT DEFAULT '[]'")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE fleet_records ADD COLUMN image_path TEXT DEFAULT ''")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE orders ADD COLUMN product TEXT DEFAULT 'סולר תחבורה'")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE drivers ADD COLUMN is_terminal_driver INTEGER DEFAULT 0")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE quotes ADD COLUMN company_id TEXT DEFAULT ''")
        except Exception:
            pass
        for col in ["remind_at TEXT DEFAULT NULL", "reminded INTEGER NOT NULL DEFAULT 0"]:
            try:
                conn.execute(f"ALTER TABLE personal_tasks ADD COLUMN {col}")
            except Exception:
                pass
        try:
            conn.execute("ALTER TABLE quotes ADD COLUMN service_type TEXT DEFAULT 'צובר'")
        except Exception:
            pass
        # קישורים חד-פעמיים ללקוחות מזדמנים (נשלחים אחרי סגירת עסקה טלפונית)
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS order_alert_messages (
                wamid      TEXT PRIMARY KEY,
                order_id   INTEGER NOT NULL,
                created_at TEXT DEFAULT (datetime('now', 'localtime'))
            );
            CREATE TABLE IF NOT EXISTS customer_past_sites (
                customer_id INTEGER NOT NULL,
                address     TEXT NOT NULL,
                driver_id   INTEGER DEFAULT NULL,
                last_date   TEXT NOT NULL,
                PRIMARY KEY (customer_id, address)
            );
            CREATE TABLE IF NOT EXISTS customer_links (
                token       TEXT PRIMARY KEY,
                label       TEXT DEFAULT '',
                quantity    TEXT DEFAULT '',
                order_date  TEXT DEFAULT '',
                created_at  TEXT DEFAULT (datetime('now', 'localtime')),
                used_at     TEXT DEFAULT NULL,
                customer_id INTEGER DEFAULT NULL,
                order_id    INTEGER DEFAULT NULL
            );
        """)
        try:
            conn.execute("ALTER TABLE customer_links ADD COLUMN product TEXT DEFAULT 'סולר תחבורה'")
        except Exception:
            pass
        # סמן נהגי מסוף ידועים אוטומטית
        conn.execute("UPDATE drivers SET is_terminal_driver = 1 WHERE name LIKE '%ישראל מזרחי%' AND is_terminal_driver = 0")

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS terminal_trips (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                driver_id    INTEGER,
                trip_date    TEXT NOT NULL,
                fuel_company TEXT DEFAULT '',
                cert_number  TEXT DEFAULT '',
                compartments TEXT DEFAULT '[]',
                notes        TEXT DEFAULT '',
                created_at   TEXT DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (driver_id) REFERENCES drivers(id)
            );
        """)

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS fleet_trucks (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                name         TEXT NOT NULL,
                plate_number TEXT DEFAULT '',
                driver_id    INTEGER,
                tanker_volume TEXT DEFAULT '',
                notes        TEXT DEFAULT '',
                created_at   TEXT DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (driver_id) REFERENCES drivers(id)
            );

            CREATE TABLE IF NOT EXISTS fleet_records (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                truck_id     INTEGER NOT NULL,
                category     TEXT NOT NULL,
                title        TEXT DEFAULT '',
                event_date   TEXT DEFAULT '',
                expiry_date  TEXT DEFAULT '',
                cost         REAL DEFAULT 0,
                notes        TEXT DEFAULT '',
                created_at   TEXT DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (truck_id) REFERENCES fleet_trucks(id)
            );
            CREATE TABLE IF NOT EXISTS hashavshevet_data (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                uploaded_at TEXT DEFAULT (datetime('now','localtime')),
                period      TEXT DEFAULT '',
                data_json   TEXT NOT NULL
            );
        """)

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS recurring_orders (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id   INTEGER,
                customer_name TEXT NOT NULL,
                site_address  TEXT NOT NULL,
                contact_name  TEXT DEFAULT '',
                contact_phone TEXT DEFAULT '',
                quantity      TEXT NOT NULL,
                area          TEXT DEFAULT '',
                days_of_week  TEXT NOT NULL DEFAULT '0,1,2,3,4',
                start_date    TEXT DEFAULT '',
                end_date      TEXT DEFAULT '',
                active        INTEGER DEFAULT 1,
                created_at    TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS pending_registrations (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                phone        TEXT NOT NULL UNIQUE,
                company_name TEXT DEFAULT '',
                status       TEXT DEFAULT 'pending',
                created_at   TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS customer_contacts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                name        TEXT NOT NULL,
                phone       TEXT NOT NULL,
                active      INTEGER DEFAULT 1,
                created_at  TEXT DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            CREATE TABLE IF NOT EXISTS winter_orders (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_name       TEXT DEFAULT '',
                customer_name    TEXT NOT NULL DEFAULT '',
                customer_phone   TEXT DEFAULT '',
                address          TEXT DEFAULT '',
                city             TEXT DEFAULT '',
                contact_name     TEXT DEFAULT '',
                contact_phone    TEXT DEFAULT '',
                product          TEXT DEFAULT 'נפט',
                quantity         REAL DEFAULT 0,
                price_per_unit   REAL DEFAULT 0,
                total_price      REAL DEFAULT 0,
                payment_method   TEXT DEFAULT 'מזומן',
                delivery_date    TEXT DEFAULT '',
                status           TEXT DEFAULT 'ממתין',
                notes            TEXT DEFAULT '',
                created_at       TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS winter_agents (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL UNIQUE,
                phone      TEXT DEFAULT '',
                active     INTEGER DEFAULT 1,
                created_at TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS email_campaigns (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                subject      TEXT NOT NULL,
                content      TEXT NOT NULL,
                total_sent   INTEGER DEFAULT 0,
                total_failed INTEGER DEFAULT 0,
                total_opened INTEGER DEFAULT 0,
                sent_at      TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS email_campaign_recipients (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id INTEGER NOT NULL,
                customer_id INTEGER,
                name        TEXT NOT NULL,
                email       TEXT NOT NULL,
                status      TEXT DEFAULT 'sent',
                opened_at   TEXT DEFAULT NULL,
                FOREIGN KEY (campaign_id) REFERENCES email_campaigns(id)
            );

            CREATE TABLE IF NOT EXISTS recurring_skips (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                order_date    TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                site_address  TEXT NOT NULL,
                UNIQUE(order_date, customer_name, site_address)
            );
        """)

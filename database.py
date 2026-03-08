import sqlite3
import time
from config import DB_PATH

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_conn()
    c = conn.cursor()

    # Users (Telegram users who receive ads)
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            telegram_id INTEGER UNIQUE NOT NULL,
            username TEXT,
            ton_wallet TEXT,           -- user's TON address to receive micro-payments
            registered_at INTEGER DEFAULT (strftime('%s','now')),
            is_active INTEGER DEFAULT 1
        )
    """)

    # Deposits (crypto deposits via CryptoPay, auto-confirmed via webhook)
    c.execute("""
        CREATE TABLE IF NOT EXISTS deposits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            currency TEXT NOT NULL,
            amount REAL NOT NULL,
            invoice_id INTEGER,              -- CryptoPay invoice ID
            tx_hash TEXT,                    -- filled after payment confirmed
            status TEXT DEFAULT 'pending',   -- pending | confirmed | rejected
            created_at INTEGER DEFAULT (strftime('%s','now')),
            confirmed_at INTEGER
        )
    """)

    # Advertisers (registered via web UI)
    c.execute("""
        CREATE TABLE IF NOT EXISTS advertisers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            balance_ton REAL DEFAULT 0.0,
            created_at INTEGER DEFAULT (strftime('%s','now'))
        )
    """)

    # Ad campaigns
    c.execute("""
        CREATE TABLE IF NOT EXISTS campaigns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            advertiser_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            memo_text TEXT NOT NULL,           -- text sent in TON tx memo (max ~500 chars)
            budget_ton REAL NOT NULL,          -- total TON budget (incl. fees)
            cost_per_user REAL NOT NULL,       -- TON sent to each user
            fee_per_user REAL NOT NULL,        -- platform fee per user
            users_reached INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',     -- pending | active | paused | completed
            created_at INTEGER DEFAULT (strftime('%s','now')),
            FOREIGN KEY(advertiser_id) REFERENCES advertisers(id)
        )
    """)

    # Ad deliveries log
    c.execute("""
        CREATE TABLE IF NOT EXISTS deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            telegram_id INTEGER NOT NULL,
            ton_wallet TEXT NOT NULL,
            tx_hash TEXT,
            amount_sent REAL NOT NULL,
            status TEXT DEFAULT 'pending',    -- pending | sent | failed
            created_at INTEGER DEFAULT (strftime('%s','now')),
            FOREIGN KEY(campaign_id) REFERENCES campaigns(id)
        )
    """)

    conn.commit()
    conn.close()
    print("✅ Database initialised.")

# ── User helpers ──────────────────────────────────────────────────────────────

def upsert_user(telegram_id: int, username: str):
    conn = get_conn()
    conn.execute("""
        INSERT INTO users (telegram_id, username)
        VALUES (?, ?)
        ON CONFLICT(telegram_id) DO UPDATE SET username=excluded.username
    """, (telegram_id, username))
    conn.commit()
    conn.close()

def get_user(telegram_id: int):
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    conn.close()
    return row

def set_user_wallet(telegram_id: int, wallet: str):
    conn = get_conn()
    conn.execute("UPDATE users SET ton_wallet=? WHERE telegram_id=?", (wallet, telegram_id))
    conn.commit()
    conn.close()

def get_all_active_users_with_wallet():
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM users WHERE is_active=1 AND ton_wallet IS NOT NULL AND ton_wallet != ''"
    ).fetchall()
    conn.close()
    return rows

# ── Deposit helpers ───────────────────────────────────────────────────────────

def create_deposit(telegram_id: int, currency: str, amount: float, invoice_id: int = None, tx_hash: str = None):
    conn = get_conn()
    conn.execute("""
        INSERT INTO deposits (telegram_id, currency, amount, invoice_id, tx_hash)
        VALUES (?, ?, ?, ?, ?)
    """, (telegram_id, currency, amount, invoice_id, tx_hash))
    conn.commit()
    conn.close()

def get_user_deposits(telegram_id: int):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM deposits WHERE telegram_id=? ORDER BY created_at DESC", (telegram_id,)
    ).fetchall()
    conn.close()
    return rows

def get_all_pending_deposits():
    conn = get_conn()
    rows = conn.execute(
        "SELECT d.*, u.username FROM deposits d JOIN users u ON d.telegram_id=u.telegram_id WHERE d.status='pending' ORDER BY d.created_at"
    ).fetchall()
    conn.close()
    return rows

def confirm_deposit(deposit_id: int):
    conn = get_conn()
    conn.execute("""
        UPDATE deposits SET status='confirmed', confirmed_at=strftime('%s','now')
        WHERE id=?
    """, (deposit_id,))
    conn.commit()
    conn.close()

def reject_deposit(deposit_id: int):
    conn = get_conn()
    conn.execute("UPDATE deposits SET status='rejected' WHERE id=?", (deposit_id,))
    conn.commit()
    conn.close()

# ── Advertiser helpers ────────────────────────────────────────────────────────

def create_advertiser(email: str, password_hash: str):
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO advertisers (email, password_hash) VALUES (?, ?)",
            (email, password_hash)
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()

def get_advertiser_by_email(email: str):
    conn = get_conn()
    row = conn.execute("SELECT * FROM advertisers WHERE email=?", (email,)).fetchone()
    conn.close()
    return row

def get_advertiser_by_id(adv_id: int):
    conn = get_conn()
    row = conn.execute("SELECT * FROM advertisers WHERE id=?", (adv_id,)).fetchone()
    conn.close()
    return row

def update_advertiser_balance(adv_id: int, delta: float):
    conn = get_conn()
    conn.execute("UPDATE advertisers SET balance_ton=balance_ton+? WHERE id=?", (delta, adv_id))
    conn.commit()
    conn.close()

# ── Campaign helpers ──────────────────────────────────────────────────────────

def create_campaign(advertiser_id: int, title: str, memo_text: str,
                    budget_ton: float, cost_per_user: float, fee_per_user: float):
    conn = get_conn()
    conn.execute("""
        INSERT INTO campaigns (advertiser_id, title, memo_text, budget_ton, cost_per_user, fee_per_user)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (advertiser_id, title, memo_text, budget_ton, cost_per_user, fee_per_user))
    conn.commit()
    conn.close()

def get_active_campaigns():
    conn = get_conn()
    rows = conn.execute("""
        SELECT c.*, a.email as adv_email
        FROM campaigns c JOIN advertisers a ON c.advertiser_id=a.id
        WHERE c.status='active'
    """).fetchall()
    conn.close()
    return rows

def get_campaigns_for_advertiser(adv_id: int):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM campaigns WHERE advertiser_id=? ORDER BY created_at DESC", (adv_id,)
    ).fetchall()
    conn.close()
    return rows

def get_all_campaigns():
    conn = get_conn()
    rows = conn.execute("""
        SELECT c.*, a.email as adv_email
        FROM campaigns c JOIN advertisers a ON c.advertiser_id=a.id
        ORDER BY c.created_at DESC
    """).fetchall()
    conn.close()
    return rows

def set_campaign_status(campaign_id: int, status: str):
    conn = get_conn()
    conn.execute("UPDATE campaigns SET status=? WHERE id=?", (status, campaign_id))
    conn.commit()
    conn.close()

def increment_users_reached(campaign_id: int):
    conn = get_conn()
    conn.execute("UPDATE campaigns SET users_reached=users_reached+1 WHERE id=?", (campaign_id,))
    conn.commit()
    conn.close()

# ── Delivery helpers ──────────────────────────────────────────────────────────

def already_delivered(campaign_id: int, telegram_id: int) -> bool:
    conn = get_conn()
    row = conn.execute(
        "SELECT id FROM deliveries WHERE campaign_id=? AND telegram_id=? AND status='sent'",
        (campaign_id, telegram_id)
    ).fetchone()
    conn.close()
    return row is not None

def log_delivery(campaign_id: int, telegram_id: int, ton_wallet: str, amount: float):
    conn = get_conn()
    cur = conn.execute("""
        INSERT INTO deliveries (campaign_id, telegram_id, ton_wallet, amount_sent)
        VALUES (?, ?, ?, ?)
    """, (campaign_id, telegram_id, ton_wallet, amount))
    delivery_id = cur.lastrowid
    conn.commit()
    conn.close()
    return delivery_id

def update_delivery(delivery_id: int, tx_hash: str, status: str):
    conn = get_conn()
    conn.execute(
        "UPDATE deliveries SET tx_hash=?, status=? WHERE id=?",
        (tx_hash, status, delivery_id)
    )
    conn.commit()
    conn.close()

def get_admin_stats():
    conn = get_conn()
    stats = {
        "total_users":       conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "active_users":      conn.execute("SELECT COUNT(*) FROM users WHERE is_active=1 AND ton_wallet IS NOT NULL").fetchone()[0],
        "total_advertisers": conn.execute("SELECT COUNT(*) FROM advertisers").fetchone()[0],
        "total_campaigns":   conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0],
        "active_campaigns":  conn.execute("SELECT COUNT(*) FROM campaigns WHERE status='active'").fetchone()[0],
        "total_deliveries":  conn.execute("SELECT COUNT(*) FROM deliveries WHERE status='sent'").fetchone()[0],
        "pending_deposits":  conn.execute("SELECT COUNT(*) FROM deposits WHERE status='pending'").fetchone()[0],
    }
    conn.close()
    return stats

def get_deposit_by_invoice_id(invoice_id: int):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM deposits WHERE invoice_id=?", (invoice_id,)
    ).fetchone()
    conn.close()
    return row

def confirm_deposit_by_invoice(invoice_id: int, tx_hash: str = None):
    conn = get_conn()
    conn.execute("""
        UPDATE deposits
        SET status='confirmed', confirmed_at=strftime('%s','now'), tx_hash=?
        WHERE invoice_id=?
    """, (tx_hash, invoice_id))
    conn.commit()
    conn.close()
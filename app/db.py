"""SQLite access layer: one connection per request, WAL, foreign keys on."""
import hashlib
import os
import shutil
import sqlite3

from flask import g

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("GYMBOOK_DB", os.path.join(ROOT, "gymbook.db"))

# Demo credentials. Kept out of schema.sql on purpose: authentication is an
# application concern, not part of the gym's domain model.
DEMO_PASSWORD = "7777777"
ACCOUNTS = [
    # username, display name, role
    ("member",  "Member",        "member"),
    ("desk",    "Front desk",    "desk"),
    ("coach",   "Coach",         "coach"),
    ("manager", "Manager",       "manager"),
]


def hash_password(username, password):
    return hashlib.sha256(f"{username}:{password}".encode()).hexdigest()


def ensure_auth(con):
    """Create the credential table and seed the four demo accounts."""
    con.execute("""
        CREATE TABLE IF NOT EXISTS app_user (
            username      TEXT PRIMARY KEY,
            password_hash TEXT NOT NULL,
            role          TEXT NOT NULL,
            display_name  TEXT NOT NULL,
            member_id     INTEGER,
            coach_id      INTEGER
        )""")
    cols = [r[1] for r in con.execute("PRAGMA table_info(app_user)")]
    if "coach_id" not in cols:
        con.execute("ALTER TABLE app_user ADD COLUMN coach_id INTEGER")
    # backfill bindings for databases created before the column existed
    con.execute("UPDATE app_user SET coach_id=(SELECT MIN(coach_id) FROM coach)"
                " WHERE role='coach' AND coach_id IS NULL")
    con.execute("UPDATE app_user SET member_id="
                "(SELECT MIN(member_id) FROM membership_card WHERE status='active')"
                " WHERE role='member' AND member_id IS NULL")

    if con.execute("SELECT COUNT(*) FROM app_user").fetchone()[0]:
        return
    row = con.execute("""
        SELECT member_id FROM membership_card
        WHERE status = 'active'
          AND date('now','localtime') BETWEEN date(start_date) AND date(end_date)
        ORDER BY member_id LIMIT 1""").fetchone()
    member_id = row[0] if row else None
    coach = con.execute("SELECT coach_id FROM coach ORDER BY coach_id LIMIT 1").fetchone()
    coach_id = coach[0] if coach else None
    con.executemany(
        "INSERT INTO app_user(username,password_hash,role,display_name,member_id,coach_id)"
        " VALUES (?,?,?,?,?,?)",
        [(u, hash_password(u, DEMO_PASSWORD), role, name,
          member_id if role == "member" else None,
          coach_id if role == "coach" else None)
         for u, name, role in ACCOUNTS])


def connect():
    con = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA busy_timeout = 5000")
    return con


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, params=(), one=False):
    cur = get_db().execute(sql, params)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def write_transaction(fn):
    """Run fn(con) inside BEGIN IMMEDIATE so writers queue instead of racing."""
    con = get_db()
    con.execute("BEGIN IMMEDIATE")
    try:
        out = fn(con)
        con.execute("COMMIT")
        return out
    except Exception:
        con.execute("ROLLBACK")
        raise


SEED_PATH = os.path.join(ROOT, "db", "seed.db")


def reset_to_seed():
    """Restore the database from the pristine seed copy.

    Every request holds its own connection, so the caller must make sure the
    app is not mid-transaction; the dev server serialises this well enough for
    a demo reset button.
    """
    if not os.path.exists(SEED_PATH):
        raise RuntimeError("db/seed.db is missing — run db/generate_data.py first")
    close_db()
    for suffix in ("", "-wal", "-shm"):
        path = DB_PATH + suffix
        if os.path.exists(path):
            os.remove(path)
    shutil.copy(SEED_PATH, DB_PATH)
    con = connect()
    try:
        ensure_auth(con)          # the seed has no credentials table
        con.commit()
    finally:
        con.close()

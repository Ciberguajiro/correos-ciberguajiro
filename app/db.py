import sqlite3
from pathlib import Path

PER_PAGE = 40

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    dedupe_key TEXT NOT NULL UNIQUE,
    message_id TEXT,
    folder TEXT,
    uid INTEGER,
    date_utc TEXT,
    from_addr TEXT,
    to_addr TEXT,
    subject TEXT,
    snippet TEXT,
    body_text TEXT,
    kind TEXT NOT NULL DEFAULT 'other',
    report_json TEXT,
    eml_path TEXT,
    attachment_names TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_messages_date ON messages(date_utc);
CREATE INDEX IF NOT EXISTS idx_messages_kind ON messages(kind);
CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def insert_message(con: sqlite3.Connection, values: dict) -> bool:
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    cur = con.execute(
        f"INSERT OR IGNORE INTO messages ({cols}) VALUES ({marks})",
        list(values.values()),
    )
    return cur.rowcount > 0


def message_exists(con: sqlite3.Connection, dedupe_key: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM messages WHERE dedupe_key = ?", (dedupe_key,)
    ).fetchone()
    return row is not None


def list_messages(con, q: str = "", kind: str = "", page: int = 1):
    where, args = [], []
    if q:
        where.append("(subject LIKE ? OR from_addr LIKE ? OR body_text LIKE ?)")
        args += [f"%{q}%"] * 3
    if kind in ("report", "other"):
        where.append("kind = ?")
        args.append(kind)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    total = con.execute(
        f"SELECT COUNT(*) FROM messages {clause}", args
    ).fetchone()[0]
    rows = con.execute(
        f"""SELECT id, date_utc, from_addr, subject, kind, snippet, attachment_names
            FROM messages {clause}
            ORDER BY date_utc DESC, id DESC
            LIMIT ? OFFSET ?""",
        args + [PER_PAGE, (page - 1) * PER_PAGE],
    ).fetchall()
    return rows, total


def get_message(con, mid: int):
    return con.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()


def counts(con):
    row = con.execute(
        "SELECT COUNT(*) AS total, SUM(kind = 'report') AS reports FROM messages"
    ).fetchone()
    return row["total"], row["reports"] or 0


def get_state(con, key: str) -> str | None:
    row = con.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_state(con, key: str, value: str) -> None:
    con.execute(
        "INSERT INTO state (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )

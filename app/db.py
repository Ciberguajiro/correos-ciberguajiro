import re
import sqlite3
from pathlib import Path

PER_PAGE = 40
SCHEMA_VERSION = 2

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
CREATE INDEX IF NOT EXISTS idx_messages_kind_date ON messages(kind, date_utc);
CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    subject, from_addr, body_text,
    content='messages', content_rowid='id', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, subject, from_addr, body_text)
    VALUES (new.id, new.subject, new.from_addr, new.body_text);
END;
CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, subject, from_addr, body_text)
    VALUES ('delete', old.id, old.subject, old.from_addr, old.body_text);
END;
CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE OF subject, from_addr, body_text ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, subject, from_addr, body_text)
    VALUES ('delete', old.id, old.subject, old.from_addr, old.body_text);
    INSERT INTO messages_fts(rowid, subject, from_addr, body_text)
    VALUES (new.id, new.subject, new.from_addr, new.body_text);
END;
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=5.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA busy_timeout=5000")
    _migrate(con)
    return con


def _migrate(con: sqlite3.Connection) -> None:
    version = con.execute("PRAGMA user_version").fetchone()[0]
    if version >= SCHEMA_VERSION:
        return
    con.executescript(SCHEMA)
    con.executescript(FTS_SCHEMA)
    con.execute("INSERT INTO messages_fts(messages_fts) VALUES ('rebuild')")
    con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    con.commit()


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


def _fts_terms(q: str) -> str:
    tokens = re.findall(r"\w+", q)
    return " ".join(f"{token}*" for token in tokens)


def _like_clause() -> str:
    return "(subject LIKE ? OR from_addr LIKE ? OR body_text LIKE ?)"


def list_messages(con, q: str = "", kind: str = "", page: int = 1):
    where, args = [], []
    if q:
        terms = _fts_terms(q)
        if terms:
            where.append(
                "id IN (SELECT rowid FROM messages_fts WHERE messages_fts MATCH ?)"
            )
            args.append(terms)
        else:
            where.append(_like_clause())
            args += [f"%{q}%"] * 3
    if kind in ("report", "other"):
        where.append("kind = ?")
        args.append(kind)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    select = f"""SELECT id, date_utc, from_addr, subject, kind, snippet, attachment_names,
                        COUNT(*) OVER() AS total_count
                 FROM messages {clause}
                 ORDER BY date_utc DESC, id DESC
                 LIMIT ? OFFSET ?"""
    params = args + [PER_PAGE, (page - 1) * PER_PAGE]
    try:
        rows = con.execute(select, params).fetchall()
    except sqlite3.OperationalError:
        if not q:
            raise
        like_clause = f"WHERE {_like_clause()}" + (" AND kind = ?" if kind in ("report", "other") else "")
        like_args = [f"%{q}%"] * 3 + ([kind] if kind in ("report", "other") else [])
        rows = con.execute(
            f"""SELECT id, date_utc, from_addr, subject, kind, snippet, attachment_names,
                       COUNT(*) OVER() AS total_count
                FROM messages {like_clause}
                ORDER BY date_utc DESC, id DESC
                LIMIT ? OFFSET ?""",
            like_args + [PER_PAGE, (page - 1) * PER_PAGE],
        ).fetchall()
    total = rows[0]["total_count"] if rows else 0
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

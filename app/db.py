import json
import re
import sqlite3
from pathlib import Path

PER_PAGE = 40
SCHEMA_VERSION = 3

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
    report_type TEXT,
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
    if version < 2:
        con.executescript(FTS_SCHEMA)
        con.execute("INSERT INTO messages_fts(messages_fts) VALUES ('rebuild')")
    cols = {row[1] for row in con.execute("PRAGMA table_info(messages)")}
    if "report_type" not in cols:
        con.execute("ALTER TABLE messages ADD COLUMN report_type TEXT")
        rows = con.execute(
            "SELECT id, report_json FROM messages "
            "WHERE kind = 'report' AND report_json IS NOT NULL"
        ).fetchall()
        for row in rows:
            try:
                title = json.loads(row["report_json"]).get("title")
            except (ValueError, AttributeError):
                continue
            if title:
                con.execute(
                    "UPDATE messages SET report_type = ? WHERE id = ?",
                    (title, row["id"]),
                )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_messages_type_date "
        "ON messages(report_type, date_utc)"
    )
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


def list_messages(
    con,
    q: str = "",
    kind: str = "",
    page: int = 1,
    date_from: str = "",
    date_to: str = "",
    report_type: str = "",
    sender: str = "",
):
    def filters(like: bool = False):
        where, args = [], []
        if q:
            if like:
                where.append(_like_clause())
                args.extend([f"%{q}%"] * 3)
            else:
                terms = _fts_terms(q)
                if terms:
                    where.append(
                        "id IN (SELECT rowid FROM messages_fts WHERE messages_fts MATCH ?)"
                    )
                    args.append(terms)
                else:
                    where.append(_like_clause())
                    args.extend([f"%{q}%"] * 3)
        if kind in ("report", "other"):
            where.append("kind = ?")
            args.append(kind)
        if report_type:
            where.append("report_type = ?")
            args.append(report_type)
        if sender:
            where.append("from_addr = ?")
            args.append(sender)
        if date_from:
            where.append("substr(date_utc, 1, 10) >= ?")
            args.append(date_from)
        if date_to:
            where.append("substr(date_utc, 1, 10) <= ?")
            args.append(date_to)
        return where, args

    select = """SELECT id, date_utc, from_addr, subject, kind, snippet, attachment_names,
                       COUNT(*) OVER() AS total_count
                FROM messages {clause}
                ORDER BY date_utc DESC, id DESC
                LIMIT ? OFFSET ?"""

    def run(like: bool = False):
        where, args = filters(like=like)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        return con.execute(
            select.format(clause=clause), args + [PER_PAGE, (page - 1) * PER_PAGE]
        ).fetchall()

    try:
        rows = run()
    except sqlite3.OperationalError:
        if not q:
            raise
        rows = run(like=True)
    total = rows[0]["total_count"] if rows else 0
    return rows, total


def report_types(con):
    return [
        row["report_type"]
        for row in con.execute(
            "SELECT report_type, COUNT(*) AS n FROM messages "
            "WHERE kind = 'report' AND report_type IS NOT NULL AND report_type != '' "
            "GROUP BY report_type ORDER BY n DESC, report_type"
        )
    ]


def recent_reports(con, report_type: str, limit: int = 30):
    return [
        json.loads(row["report_json"])
        for row in con.execute(
            "SELECT report_json FROM messages "
            "WHERE kind = 'report' AND report_type = ? "
            "ORDER BY date_utc DESC, id DESC LIMIT ?",
            (report_type, limit),
        )
        if row["report_json"]
    ]


def senders(con):
    return [
        row["from_addr"]
        for row in con.execute(
            "SELECT DISTINCT from_addr FROM messages "
            "WHERE from_addr IS NOT NULL AND from_addr != '' ORDER BY from_addr"
        )
    ]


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

import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import db

OLD_SCHEMA = """
CREATE TABLE messages (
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
CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
PRAGMA user_version = 2;
"""


def _msg(key, subject, body, kind="report", date="2026-01-01T00:00:00", **extra):
    values = {
        "dedupe_key": key,
        "message_id": key,
        "subject": subject,
        "from_addr": "x@y.com",
        "to_addr": "z@y.com",
        "body_text": body,
        "kind": kind,
        "date_utc": date,
    }
    values.update(extra)
    return values


class MigrationTest(unittest.TestCase):
    def test_migra_fts_y_reabre(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.db"
            con = db.connect(path)
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
            con.close()

            con = db.connect(path)
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
            con.close()

    def test_migra_v2_y_rellena_tipo(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            con = sqlite3.connect(path)
            con.executescript(OLD_SCHEMA)
            con.execute(
                "INSERT INTO messages (dedupe_key, subject, kind, report_json, date_utc) "
                "VALUES ('a', 'Factura: 1', 'report', ?, '2026-01-01T00:00:00')",
                ('{"title": "Gastoscup", "report": "Informe"}',),
            )
            con.commit()
            con.close()

            con = db.connect(path)
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 3)
            row = con.execute("SELECT report_type FROM messages WHERE dedupe_key = 'a'").fetchone()
            self.assertEqual(row["report_type"], "Gastoscup")
            con.close()

    def test_busqueda_fts_y_filtro(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = db.connect(Path(tmp) / "t.db")
            db.insert_message(con, _msg("a", "Factura: 123", "pago de corriente"))
            db.insert_message(con, _msg("b", "Hola", "mensaje normal", kind="other"))
            con.commit()

            rows, total = db.list_messages(con, q="Factura")
            self.assertEqual(total, 1)
            self.assertEqual(rows[0]["subject"], "Factura: 123")

            rows, total = db.list_messages(con, q="corrie")
            self.assertEqual((total, rows[0]["subject"]), (1, "Factura: 123"))

            rows, total = db.list_messages(con, kind="other")
            self.assertEqual((total, rows[0]["subject"]), (1, "Hola"))

            rows, total = db.list_messages(con, q="inexistente")
            self.assertEqual((total, rows), (0, []))
            con.close()

    def test_filtros_fecha_tipo_y_remitente(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = db.connect(Path(tmp) / "t.db")
            db.insert_message(con, _msg(
                "a", "Factura: 1", "gasto", date="2026-11-01T10:00:00",
                report_type="Gastoscup", from_addr="a@x.com",
            ))
            db.insert_message(con, _msg(
                "b", "Factura: 2", "venta", date="2026-12-01T10:00:00",
                report_type="Ventamonedas", from_addr="b@x.com",
            ))
            con.commit()

            rows, total = db.list_messages(con, date_from="2026-11-15", date_to="2026-12-31")
            self.assertEqual((total, rows[0]["subject"]), (1, "Factura: 2"))
            rows, total = db.list_messages(con, report_type="Gastoscup")
            self.assertEqual((total, rows[0]["subject"]), (1, "Factura: 1"))
            rows, total = db.list_messages(con, sender="b@x.com")
            self.assertEqual((total, rows[0]["subject"]), (1, "Factura: 2"))
            rows, total = db.list_messages(
                con, q="venta", kind="report", report_type="Ventamonedas",
                sender="b@x.com", date_from="2026-12-01", date_to="2026-12-01",
            )
            self.assertEqual(total, 1)
            con.close()

    def test_trigger_mantiene_fts(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = db.connect(Path(tmp) / "t.db")
            db.insert_message(con, _msg("a", "Viejo", "texto viejo"))
            con.commit()
            con.execute("UPDATE messages SET body_text='gasto nuevo' WHERE dedupe_key='a'")
            con.commit()
            rows, total = db.list_messages(con, q="gasto")
            self.assertEqual((total, rows[0]["subject"]), (1, "Viejo"))
            con.execute("DELETE FROM messages WHERE dedupe_key='a'")
            con.commit()
            rows, total = db.list_messages(con, q="gasto")
            self.assertEqual(total, 0)
            con.close()


if __name__ == "__main__":
    unittest.main()

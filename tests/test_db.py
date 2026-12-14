import tempfile
import unittest
from pathlib import Path

from app import db


def _msg(key, subject, body, kind="report", date="2026-01-01T00:00:00"):
    return {
        "dedupe_key": key,
        "message_id": key,
        "subject": subject,
        "from_addr": "x@y.com",
        "to_addr": "z@y.com",
        "body_text": body,
        "kind": kind,
        "date_utc": date,
    }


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

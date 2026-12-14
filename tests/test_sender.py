import smtplib
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from app import db, sender
from app.config import Settings
from app.report_schema import build_schema, initial_payload, normalize_report
from app.sanitizer import parse_report

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 14, 10, 30, 0)
CODE = "1797258600.42JO"


def gastos_report():
    return parse_report((FIXTURES / "gastos.html").read_text(encoding="utf-8"))


def sample_report():
    schema = build_schema([gastos_report()], "Gastoscup")
    payload = initial_payload(schema, CODE, NOW)
    return normalize_report(schema, payload, CODE, NOW)


class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.logged = None
        self.sent = None
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def login(self, user, password):
        self.logged = (user, password)

    def send_message(self, msg):
        self.sent = msg


class SenderTest(unittest.TestCase):
    def setUp(self):
        FakeSMTP.instances = []
        self.tmp = tempfile.TemporaryDirectory()
        data_dir = Path(self.tmp.name)
        self.con = db.connect(data_dir / "correos.db")
        self.cfg = Settings(
            email="yo@example.com",
            password="secreto",
            imap_host="imap.example.com",
            imap_port=993,
            smtp_host="smtp.example.com",
            smtp_port=465,
            mailbox="[Gmail]/Todos",
            months=6,
            data_dir=data_dir,
            host="127.0.0.1",
            port=8000,
        )

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def test_render_y_parse_roundtrip(self):
        report = sample_report()
        parsed = parse_report(sender.render_report_html(report))
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["title"], "Gastoscup")
        self.assertEqual(parsed["report"], "Informe de gastos CUP")
        self.assertEqual(len(parsed["tables"]), 2)
        movimiento = parsed["tables"][1]["rows"][0]
        self.assertEqual(movimiento[1], CODE)
        self.assertEqual(movimiento[6], "miami")

    def test_envia_y_guarda_copia_local(self):
        with patch("app.sender.smtplib.SMTP_SSL", FakeSMTP):
            mid = sender.send_report(
                self.con, self.cfg, "destino@example.com", sample_report(),
                CODE, "demo", NOW,
            )
        fake = FakeSMTP.instances[0]
        self.assertEqual((fake.host, fake.port), ("smtp.example.com", 465))
        self.assertEqual(fake.logged, ("yo@example.com", "secreto"))
        msg = fake.sent
        self.assertEqual(msg["To"], "destino@example.com")
        self.assertTrue(msg["Subject"].startswith(f"Factura: {CODE}_demoMon 14-Dec-2026"))
        attachments = [part for part in msg.walk() if part.get_filename()]
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0].get_content_type(), "application/txt")
        self.assertTrue(attachments[0].get_filename().startswith(f"Factura: {CODE}_demo"))
        self.assertTrue(attachments[0].get_filename().endswith(".html"))

        row = db.get_message(self.con, mid)
        self.assertEqual(row["folder"], "Sent-local")
        self.assertEqual(row["report_type"], "Gastoscup")
        self.assertTrue(Path(row["eml_path"]).exists())

    def test_credenciales_smtp_rechazadas(self):
        class Reject(FakeSMTP):
            def login(self, user, password):
                raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

        with patch("app.sender.smtplib.SMTP_SSL", Reject):
            with self.assertRaises(sender.SendError) as ctx:
                sender.send_report(
                    self.con, self.cfg, "destino@example.com", sample_report(),
                    CODE, "demo", NOW,
                )
        self.assertIn("contraseña de aplicación", str(ctx.exception))
        self.assertEqual(db.counts(self.con)[0], 0)

    def test_codigo_unico(self):
        self.assertTrue(sender.code_available(self.con, CODE))
        db.insert_message(self.con, {
            "dedupe_key": "x",
            "subject": f"Factura: {CODE}_demo",
            "kind": "report",
            "date_utc": NOW.isoformat(),
        })
        self.con.commit()
        self.assertFalse(sender.code_available(self.con, CODE))
        nuevo = sender.generate_code(self.con, NOW)
        self.assertNotEqual(nuevo, CODE)
        self.assertTrue(sender.code_available(self.con, nuevo))


if __name__ == "__main__":
    unittest.main()

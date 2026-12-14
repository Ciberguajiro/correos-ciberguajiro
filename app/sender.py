"""Genera, envía por SMTP y guarda localmente reportes contables."""

import hashlib
import html
import random
import re
import smtplib
import socket
import time
from datetime import datetime
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid

from . import db
from .config import Settings
from .report_schema import fmt_legacy
from .sanitizer import report_to_text

CODE_RE = re.compile(r"^\d{10}\.\d{1,2}JO$")


class SendError(RuntimeError):
    pass


def generate_code(con, now: datetime | None = None) -> str:
    now = now or datetime.now()
    base = int(now.timestamp())
    for _ in range(200):
        code = f"{base}.{random.randint(1, 99)}JO"
        exists = con.execute(
            "SELECT 1 FROM messages WHERE subject LIKE ? OR report_json LIKE ? LIMIT 1",
            (f"%{code}%", f"%{code}%"),
        ).fetchone()
        if exists is None:
            return code
        time.sleep(0.02)
    raise SendError("No se pudo generar un código de factura único.")


def code_available(con, code: str) -> bool:
    if not CODE_RE.match(code or ""):
        return False
    return con.execute(
        "SELECT 1 FROM messages WHERE subject LIKE ? OR report_json LIKE ? LIMIT 1",
        (f"%{code}%", f"%{code}%"),
    ).fetchone() is None


def render_report_html(report: dict) -> str:
    esc = html.escape
    head_fields = []
    for field in report.get("fields", []):
        label, value, note = field["label"], field.get("value", ""), field.get("note", "")
        suffix = f" ({note})" if note else ""
        lower = label.lower()
        if lower == "reporte":
            head_fields.append(f'<p class="reporte">Reporte: {esc(value)}</p>')
        elif lower == "factura":
            head_fields.append(
                f'<p class="factura">Factura: {esc(value)}{esc(suffix)}</p>'
            )
        elif lower == "dirección":
            head_fields.append(f"<p>{esc(value)}</p>")
        else:
            head_fields.append(f"<p>{esc(label)}: {esc(value)}{esc(suffix)}</p>")
    comment = report.get("comment") or ""
    comment_html = ""
    if comment:
        title = report.get("comment_title") or "Comentario"
        comment_html = (
            f"<div><p>{esc(title)}</p><p>{esc(comment)}</p></div>"
        )
    tables_html = []
    for table in report.get("tables", []):
        head = "".join(f"<th>{esc(h)}</th>" for h in table["headers"])
        body = []
        for row in table["rows"]:
            cells = "".join(f"<td>{esc(cell)}</td>" for cell in row)
            body.append(f"<tr>{cells}</tr>")
        tables_html.append(
            '<div id="tabla"><table>'
            f'<tr class="inicio">{head}</tr>{"".join(body)}'
            "</table></div>"
        )
    footer = "".join(
        f'<p class="fin">{esc(line)}</p>'
        for line in report.get("footer") or ["ADA 2025", "LEDEA AUTO A/C PARTS GROUP CORP"]
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="es"><head><meta charset="utf-8">'
        f"<title>{esc(report.get('title', ''))}</title></head>"
        '<body style="display: flex;flex-direction: column;">\n'
        '<div id="dir"><div style="display:flex; justify-content: space-between;">'
        f'<div>{"".join(head_fields)}</div>{comment_html}</div></div>\n'
        f'{"".join(tables_html)}\n'
        f'<div id="fin">{footer}</div>\n'
        "</body></html>"
    )


def _filename(code: str, user: str, now: datetime) -> str:
    return f"Factura: {code}_{user}{fmt_legacy(now).replace(':', '-')}.html"


def build_message(cfg: Settings, to: str, report: dict, code: str, user: str, now: datetime) -> EmailMessage:
    subject = f"Factura: {code}_{user}{fmt_legacy(now)}"
    msg = EmailMessage()
    msg["From"] = cfg.email
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = format_datetime(now.astimezone())
    msg["Message-ID"] = make_msgid(domain=cfg.email.split("@")[-1])
    msg.set_content(report_to_text(report))
    msg.add_attachment(
        render_report_html(report).encode("utf-8"),
        maintype="application",
        subtype="txt",
        filename=_filename(code, user, now),
    )
    return msg


def send_report(con, cfg: Settings, to: str, report: dict, code: str, user: str,
                now: datetime | None = None) -> int:
    now = now or datetime.now()
    msg = build_message(cfg, to, report, code, user, now)
    try:
        with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=30) as smtp:
            smtp.login(cfg.email, cfg.password)
            smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        raise SendError(
            "SMTP rechazó las credenciales. Usá una contraseña de aplicación de Gmail."
        ) from exc
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused) as exc:
        raise SendError("El servidor rechazó el destinatario.") from exc
    except (socket.timeout, TimeoutError, OSError) as exc:
        raise SendError(
            "No se pudo conectar con el servidor SMTP. Revisá la conexión a internet."
        ) from exc
    except smtplib.SMTPException as exc:
        raise SendError(f"No se pudo enviar el correo: {exc}") from exc

    raw = msg.as_bytes()
    cfg.eml_dir.mkdir(parents=True, exist_ok=True)
    stem = hashlib.sha256(raw).hexdigest()[:24]
    eml_path = cfg.eml_dir / f"{stem}.eml"
    eml_path.write_bytes(raw)
    from .mail import _parse_message

    record = _parse_message(raw, "Sent-local", 0)
    record.pop("raw", None)
    record["eml_path"] = str(eml_path)
    db.insert_message(con, record)
    con.commit()
    row = con.execute(
        "SELECT id FROM messages WHERE dedupe_key = ?", (record["dedupe_key"],)
    ).fetchone()
    return row["id"]

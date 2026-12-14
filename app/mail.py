import email
import hashlib
import imaplib
import json
import time
from datetime import datetime, timedelta
from email.header import decode_header
from email.utils import parsedate_to_datetime

from . import db
from .config import Settings
from .sanitizer import html_to_text, parse_report, report_to_text

MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def _decode_header(value: str | None) -> str:
    if not value:
        return ""
    parts = []
    for text, charset in decode_header(value):
        if isinstance(text, bytes):
            parts.append(text.decode(charset or "utf-8", "replace"))
        else:
            parts.append(text)
    return "".join(parts)


def _decode_part(part) -> str:
    payload = part.get_payload(decode=True) or b""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, "replace")
    except LookupError:
        return payload.decode("utf-8", "replace")


def _since(dt: datetime) -> str:
    return f"{dt.day:02d}-{MONTHS[dt.month - 1]}-{dt.year}"


def connect(cfg: Settings) -> imaplib.IMAP4_SSL:
    if not cfg.email or not cfg.password:
        raise SystemExit("Faltan EMAIL y PASSWORD en .env")
    box = imaplib.IMAP4_SSL(cfg.imap_host, cfg.imap_port, timeout=30)
    try:
        box.login(cfg.email, cfg.password)
    except imaplib.IMAP4.error as exc:
        raise RuntimeError(
            "IMAP rechazó las credenciales. Revisá el email y la contraseña de aplicación."
        ) from exc
    return box


def _folder(name: str) -> str:
    return name if name.startswith('"') else f'"{name}"'


def _parse_message(raw: bytes, folder: str, uid: int) -> dict:
    msg = email.message_from_bytes(raw)
    invoice_html = None
    plain, html = [], []
    attachments = []

    for part in msg.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename()
        ctype = part.get_content_type()
        if filename:
            name = _decode_header(filename)
            attachments.append(name)
            if name.lower().endswith(".html"):
                invoice_html = _decode_part(part)
            continue
        if ctype == "text/plain":
            plain.append(_decode_part(part))
        elif ctype == "text/html":
            html.append(_decode_part(part))

    report = None
    if invoice_html:
        report = parse_report(invoice_html)
    if report is None and html:
        report = parse_report(html[0])

    text = "\n".join(part for part in plain if part.strip())
    if not text and html:
        text = html_to_text(html[0])
    if report:
        text = report_to_text(report) + ("\n\n" + text if text.strip() else "")

    subject = _decode_header(msg.get("Subject"))
    date = msg.get("Date")
    try:
        date_utc = parsedate_to_datetime(date).isoformat()
    except (TypeError, ValueError):
        date_utc = datetime.now().isoformat()

    dedupe_key = msg.get("Message-ID") or "sha256:" + hashlib.sha256(raw).hexdigest()

    return {
        "dedupe_key": dedupe_key,
        "message_id": msg.get("Message-ID"),
        "folder": folder,
        "uid": uid,
        "date_utc": date_utc,
        "from_addr": _decode_header(msg.get("From")),
        "to_addr": _decode_header(msg.get("To")),
        "subject": subject,
        "snippet": " ".join(text.split())[:180],
        "body_text": text,
        "kind": "report" if report else "other",
        "report_json": json.dumps(report, ensure_ascii=False) if report else None,
        "report_type": report["title"] if report else None,
        "attachment_names": json.dumps(attachments, ensure_ascii=False),
        "raw": raw,
    }


def sync(
    cfg: Settings,
    months: int | None = None,
    invoices_only=False,
    limit=0,
    progress=None,
    should_cancel=None,
):
    months = months or cfg.months
    cfg.eml_dir.mkdir(parents=True, exist_ok=True)
    con = db.connect(cfg.db_path)
    box = connect(cfg)
    typ, data = box.select(_folder(cfg.mailbox), readonly=True)
    if typ != "OK":
        box.logout()
        raise RuntimeError(f"No se pudo abrir la carpeta IMAP {cfg.mailbox}.")
    uidvalidity = box.response("UIDVALIDITY")[1][0].decode()

    mode = "invoices" if invoices_only else "all"
    validity_key = f"uidvalidity:{cfg.mailbox}:{mode}"
    last_uid_key = f"last_uid:{cfg.mailbox}:{mode}"
    if db.get_state(con, validity_key) != uidvalidity:
        db.set_state(con, validity_key, uidvalidity)
        db.set_state(con, last_uid_key, "0")
        con.commit()
    last_uid = int(db.get_state(con, last_uid_key) or 0)

    criteria = []
    if last_uid:
        criteria.append(f"UID {last_uid + 1}:*")
    else:
        criteria.append(f"SINCE {_since(datetime.now() - timedelta(days=30 * months))}")
    if invoices_only:
        criteria.append('SUBJECT "Factura:"')

    typ, data = box.uid("SEARCH", None, *criteria)
    uids = [int(x) for x in data[0].split()]
    if limit:
        uids = uids[:limit]
    if progress:
        progress(0, len(uids), 0)
    else:
        print(f"{len(uids)} correos por descargar de {cfg.mailbox}", flush=True)

    new = invoices = 0
    for pos, uid in enumerate(uids, 1):
        if should_cancel and should_cancel():
            break
        if progress:
            progress(pos, len(uids), new)
        typ, data = box.uid("FETCH", str(uid), "(RFC822)")
        if typ != "OK" or not data or not isinstance(data[0], tuple):
            time.sleep(1)
            typ, data = box.uid("FETCH", str(uid), "(RFC822)")
        if typ != "OK" or not data or not isinstance(data[0], tuple):
            continue
        record = _parse_message(data[0][1], cfg.mailbox, uid)
        raw = record.pop("raw")
        if db.message_exists(con, record["dedupe_key"]):
            db.set_state(con, last_uid_key, str(uid))
            con.commit()
            continue
        stem = hashlib.sha256(raw).hexdigest()[:24]
        eml_path = cfg.eml_dir / f"{stem}.eml"
        eml_path.write_bytes(raw)
        record["eml_path"] = str(eml_path)
        if db.insert_message(con, record):
            new += 1
            invoices += record["kind"] == "report"
        db.set_state(con, last_uid_key, str(uid))
        con.commit()
        if not progress and (pos % 25 == 0 or pos == len(uids)):
            print(f"  {pos}/{len(uids)} — nuevas: {new}", flush=True)

    box.logout()
    total, inv_total = db.counts(con)
    if not progress:
        print(
            f"Listo. Nuevos: {new} ({invoices} reportes). "
            f"En base: {total} correos, {inv_total} reportes."
        )
    return new, invoices

import json
import logging
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode, urlparse

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import __version__, db, mail, report_schema, sender, sync_runner
from .config import save_settings, settings
from .logging_setup import setup_logging

setup_logging()
log = logging.getLogger("correos.web")

BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE / "templates"))
app = FastAPI(title="CiberGuajiro Correos", version=__version__)

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EMAIL_RE = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")


def _url_query(params: dict, **overrides) -> str:
    merged = {**params, **overrides}
    items = [(key, value) for key, value in merged.items() if value not in ("", None)]
    return "?" + urlencode(items) if items else "?"


templates.env.globals["url_query"] = _url_query


def _clean_date(value: str) -> str:
    value = (value or "").strip()
    if not DATE_RE.match(value):
        return ""
    try:
        date.fromisoformat(value)
    except ValueError:
        return ""
    return value


def get_con():
    con = db.connect(settings().db_path)
    try:
        yield con
    finally:
        con.close()


def _same_origin(request: Request) -> None:
    source = request.headers.get("origin") or request.headers.get("referer")
    if not source:
        return
    if urlparse(source).netloc != request.headers.get("host", ""):
        raise HTTPException(403, "Origen no permitido.")


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    if request.url.path.startswith(("/sync", "/health", "/config/test", "/compose")):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
    return templates.TemplateResponse(
        request,
        "error.html",
        {"code": exc.status_code, "detail": exc.detail, "version": __version__},
        status_code=exc.status_code,
    )


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    log.exception("Error no controlado en %s", request.url.path)
    if request.url.path.startswith(("/sync", "/health", "/config/test", "/compose")):
        return JSONResponse({"error": "Error interno del servidor."}, status_code=500)
    return templates.TemplateResponse(
        request,
        "error.html",
        {
            "code": 500,
            "detail": "Ocurrió un error inesperado. Revisá app.log en la carpeta de datos.",
            "version": __version__,
        },
        status_code=500,
    )


@app.get("/health")
def health():
    con = db.connect(settings().db_path)
    try:
        con.execute("SELECT 1").fetchone()
        total, reports = db.counts(con)
    finally:
        con.close()
    return {
        "ok": True,
        "version": __version__,
        "configured": settings().configured,
        "messages": total,
        "reports": reports,
        "sync_running": sync_runner.status()["running"],
    }


@app.get("/")
def index(
    request: Request,
    q: str = "",
    kind: str = "",
    tipo: str = "",
    de: str = "",
    desde: str = "",
    hasta: str = "",
    page: int = Query(1, ge=1),
    saved: int = 0,
    con=Depends(get_con),
):
    if not settings().configured:
        return RedirectResponse("/config", status_code=303)
    q = q.strip()
    date_from, date_to = _clean_date(desde), _clean_date(hasta)
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from
    rows, total = db.list_messages(
        con,
        q=q,
        kind=kind,
        page=page,
        date_from=date_from,
        date_to=date_to,
        report_type=tipo,
        sender=de,
    )
    pages = max(1, (total + db.PER_PAGE - 1) // db.PER_PAGE)
    all_total, reports = db.counts(con)
    filters = {
        "q": q,
        "kind": kind,
        "tipo": tipo,
        "de": de,
        "desde": date_from,
        "hasta": date_to,
    }
    today = date.today()
    quick_ranges = [
        (label, _url_query(filters, desde=(today - timedelta(days=days)).isoformat(),
                           hasta="", page=""))
        for label, days in (("7 días", 7), ("30 días", 30), ("6 meses", 182))
    ]
    reload_url = request.url.path + (
        "?" + request.url.query if request.url.query else ""
    )
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "rows": rows,
            "total": total,
            "pages": pages,
            "page": page,
            "q": q,
            "kind": kind,
            "filters": filters,
            "report_type": tipo,
            "sender": de,
            "date_from": date_from,
            "date_to": date_to,
            "types": db.report_types(con),
            "senders": db.senders(con),
            "quick_ranges": quick_ranges,
            "reload_url": reload_url,
            "all_total": all_total,
            "reports": reports,
            "sync": sync_runner.status(),
            "saved": saved,
            "version": __version__,
        },
    )


@app.get("/about")
def about(request: Request):
    return templates.TemplateResponse(
        request, "about.html", {"version": __version__}
    )


@app.get("/config")
def config_page(request: Request, saved: int = 0, error: str = ""):
    return templates.TemplateResponse(
        request,
        "config.html",
        {"cfg": settings(), "saved": saved, "error": error, "version": __version__},
    )


@app.post("/config")
def save_config(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    mailbox: str = Form("[Gmail]/Todos"),
    months: int = Form(6),
):
    _same_origin(request)
    current = settings()
    email = email.strip()
    mailbox = mailbox.strip() or "[Gmail]/Todos"
    password = password.strip() or current.password

    error = ""
    if "@" not in email:
        error = "Ingresá un email válido."
    elif not password:
        error = "La contraseña es obligatoria."
    elif not 1 <= months <= 120:
        error = "Los meses deben estar entre 1 y 120."

    if error:
        return templates.TemplateResponse(
            request,
            "config.html",
            {
                "cfg": current,
                "saved": 0,
                "error": error,
                "form_email": email,
                "form_mailbox": mailbox,
                "form_months": months,
                "version": __version__,
            },
            status_code=400,
        )

    save_settings(email, password, mailbox, months)
    log.info("Configuración guardada para %s", email)
    return RedirectResponse("/?saved=1", status_code=303)


@app.post("/config/test")
def test_config(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    mailbox: str = Form(""),
):
    _same_origin(request)
    current = settings()
    email = email.strip()
    password = password.strip() or current.password
    mailbox = mailbox.strip() or current.mailbox
    if "@" not in email or not password:
        return JSONResponse(
            {"ok": False, "message": "Completá email y contraseña."}, status_code=400
        )
    cfg = replace(current, email=email, password=password, mailbox=mailbox)
    try:
        box = mail.connect(cfg)
        try:
            typ, data = box.select(mail._folder(mailbox), readonly=True)
            if typ != "OK":
                return {"ok": False, "message": f"No se pudo abrir {mailbox}."}
            count = len((data[0] or b"").split())
        finally:
            box.logout()
    except Exception as exc:
        log.warning("Prueba IMAP falló: %s", exc)
        return {"ok": False, "message": str(exc)}
    return {
        "ok": True,
        "message": f"Conexión correcta. {count} correos visibles en {mailbox}.",
    }


@app.post("/sync")
def start_sync(request: Request):
    _same_origin(request)
    if not settings().configured:
        raise HTTPException(400, "Configurá las credenciales primero.")
    started = sync_runner.start()
    return {"started": started, **sync_runner.status()}


@app.post("/sync/cancel")
def cancel_sync(request: Request):
    _same_origin(request)
    sync_runner.cancel()
    return sync_runner.status()


@app.get("/sync/status")
def sync_status(con=Depends(get_con)):
    state = sync_runner.status()
    state["all_total"], state["all_reports"] = db.counts(con)
    return state


@app.get("/mail/{mid}")
def detail(request: Request, mid: int, con=Depends(get_con)):
    row = db.get_message(con, mid)
    if row is None:
        raise HTTPException(404, "Ese correo no existe.")
    try:
        report = json.loads(row["report_json"]) if row["report_json"] else None
    except ValueError:
        log.warning("report_json inválido en correo %s", mid)
        report = None
    try:
        attachments = json.loads(row["attachment_names"] or "[]")
    except ValueError:
        attachments = []
    return templates.TemplateResponse(
        request,
        "detail.html",
        {"m": row, "report": report, "attachments": attachments, "version": __version__},
    )


@app.get("/compose")
def compose_page(
    request: Request,
    tipo: str = Query("", alias="type"),
    from_id: int = Query(0, alias="from"),
    con=Depends(get_con),
):
    cfg = settings()
    if not cfg.configured:
        return RedirectResponse("/config", status_code=303)
    types = db.report_types(con)
    source = None
    if from_id:
        row = db.get_message(con, from_id)
        if row is not None and row["report_json"]:
            try:
                source = json.loads(row["report_json"])
            except ValueError:
                source = None
            if source:
                tipo = source.get("title") or tipo
    schema = initial = None
    error = ""
    if tipo and tipo in types:
        samples = db.recent_reports(con, tipo)
        if samples:
            schema = report_schema.build_schema(samples, tipo)
            now = datetime.now()
            code = sender.generate_code(con, now)
            initial = report_schema.initial_payload(schema, code, now, source)
        else:
            error = "No hay correos de ejemplo de este tipo."
    elif types:
        tipo = types[0]
        return RedirectResponse(
            f"/compose?type={tipo}" + (f"&from={from_id}" if from_id else ""),
            status_code=303,
        )
    else:
        error = "Todavía no hay reportes descargados. Sincronizá primero."
    last_to = db.get_state(con, "compose:to") or cfg.email
    return templates.TemplateResponse(
        request,
        "compose.html",
        {
            "types": types,
            "selected_type": tipo,
            "schema": schema,
            "initial": initial,
            "to": last_to,
            "error": error,
            "version": __version__,
        },
    )


async def _json_payload(request: Request) -> dict:
    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(400, "Datos del formulario inválidos.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(400, "Datos del formulario inválidos.")
    return payload


def _schema_for(con, payload: dict):
    tipo = str(payload.get("type") or "")
    samples = db.recent_reports(con, tipo) if tipo else []
    if not samples:
        raise ValueError("Tipo de reporte desconocido.")
    return report_schema.build_schema(samples, tipo)


def _pick_code(con, payload, now):
    code = str(payload.get("code") or "")
    if sender.code_available(con, code):
        return code
    return sender.generate_code(con, now)


@app.post("/compose/preview")
async def compose_preview(request: Request):
    _same_origin(request)
    payload = await _json_payload(request)
    con = db.connect(settings().db_path)
    try:
        try:
            schema = _schema_for(con, payload)
            now = datetime.now()
            code = _pick_code(con, payload, now)
            report = report_schema.normalize_report(schema, payload, code, now)
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(400, str(exc) or "Datos inválidos.") from exc
    finally:
        con.close()
    html = templates.get_template("_report.html").render(report=report)
    return {"ok": True, "html": html, "code": code}


@app.post("/compose/send")
async def compose_send(request: Request):
    _same_origin(request)
    cfg = settings()
    if not cfg.configured:
        raise HTTPException(400, "Configurá email y contraseña primero.")
    payload = await _json_payload(request)
    to = str(payload.get("to") or "").strip()
    if not EMAIL_RE.match(to) or len(to) > 254:
        raise HTTPException(400, "Ingresá un destinatario válido.")
    con = db.connect(settings().db_path)
    try:
        try:
            schema = _schema_for(con, payload)
            now = datetime.now()
            code = _pick_code(con, payload, now)
            report = report_schema.normalize_report(schema, payload, code, now)
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(400, str(exc) or "Datos inválidos.") from exc
        user = next(
            (f["value"] for f in report["fields"] if f["label"].lower() == "usuario"),
            "",
        ) or cfg.email.split("@")[0]
        try:
            mid = sender.send_report(con, cfg, to, report, code, user, now)
        except sender.SendError as exc:
            log.warning("Fallo al enviar reporte: %s", exc)
            raise HTTPException(502, str(exc)) from exc
        db.set_state(con, "compose:to", to)
        con.commit()
    finally:
        con.close()
    log.info("Reporte %s enviado a %s (correo %s)", code, to, mid)
    return {"ok": True, "id": mid, "code": code, "message": f"Correo enviado a {to}."}


@app.get("/mail/{mid}/eml")
def download_eml(mid: int, con=Depends(get_con)):
    row = db.get_message(con, mid)
    if row is None or not row["eml_path"] or not Path(row["eml_path"]).exists():
        raise HTTPException(404, "El archivo .eml no está disponible.")
    return FileResponse(
        row["eml_path"],
        media_type="message/rfc822",
        filename=f"correo-{mid}.eml",
    )

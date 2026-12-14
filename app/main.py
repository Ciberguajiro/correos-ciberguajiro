import json
import logging
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import __version__, db, mail, sync_runner
from .config import save_settings, settings
from .logging_setup import setup_logging

setup_logging()
log = logging.getLogger("correos.web")

BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE / "templates"))
app = FastAPI(title="CiberGuajiro Correos", version=__version__)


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
    if request.url.path.startswith(("/sync", "/health", "/config/test")):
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
    if request.url.path.startswith(("/sync", "/health", "/config/test")):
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
    page: int = Query(1, ge=1),
    saved: int = 0,
    con=Depends(get_con),
):
    if not settings().configured:
        return RedirectResponse("/config", status_code=303)
    q = q.strip()
    rows, total = db.list_messages(con, q=q, kind=kind, page=page)
    pages = max(1, (total + db.PER_PAGE - 1) // db.PER_PAGE)
    all_total, reports = db.counts(con)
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

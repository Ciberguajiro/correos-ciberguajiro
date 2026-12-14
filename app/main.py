import json
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import db, sync_runner
from .config import save_settings, settings

BASE = Path(__file__).resolve().parent
cfg = settings()
con = db.connect(cfg.db_path)
templates = Jinja2Templates(directory=str(BASE / "templates"))

app = FastAPI(title="CiberGuajiro Correos")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/")
def index(
    request: Request,
    q: str = "",
    kind: str = "",
    page: int = Query(1, ge=1),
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
        },
    )


@app.get("/about")
def about(request: Request):
    return templates.TemplateResponse(request, "about.html", {})


@app.get("/config")
def config_page(request: Request, saved: int = 0, error: str = ""):
    return templates.TemplateResponse(
        request,
        "config.html",
        {"cfg": settings(), "saved": saved, "error": error},
    )


@app.post("/config")
def save_config(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    mailbox: str = Form("[Gmail]/Todos"),
    months: int = Form(6),
):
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
            },
            status_code=400,
        )

    save_settings(email, password, mailbox, months)
    return RedirectResponse("/?saved=1", status_code=303)


@app.post("/sync")
def start_sync():
    if not settings().configured:
        raise HTTPException(400, "Configurá las credenciales primero.")
    return {"started": sync_runner.start(), **sync_runner.status()}


@app.get("/sync/status")
def sync_status():
    return sync_runner.status()


@app.get("/mail/{mid}")
def detail(request: Request, mid: int):
    row = db.get_message(con, mid)
    if row is None:
        raise HTTPException(404)
    report = json.loads(row["report_json"]) if row["report_json"] else None
    attachments = json.loads(row["attachment_names"] or "[]")
    return templates.TemplateResponse(
        request,
        "detail.html",
        {"m": row, "report": report, "attachments": attachments},
    )


@app.get("/mail/{mid}/eml")
def download_eml(mid: int):
    row = db.get_message(con, mid)
    if row is None or not row["eml_path"]:
        raise HTTPException(404)
    return FileResponse(
        row["eml_path"],
        media_type="message/rfc822",
        filename=f"correo-{mid}.eml",
    )

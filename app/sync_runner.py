from __future__ import annotations

import logging
import os
import subprocess
import sys
import time

from . import db, paths
from .config import settings

HEARTBEAT_STALE = 300


def _con():
    return db.connect(settings().db_path)


def _values(con) -> dict:
    rows = con.execute(
        "SELECT key, value FROM state WHERE key LIKE 'sync:%'"
    ).fetchall()
    return {row["key"][5:]: row["value"] for row in rows}


def status() -> dict:
    try:
        con = _con()
        try:
            raw = _values(con)
        finally:
            con.close()
    except Exception as exc:
        logging.getLogger("correos.sync").exception("No se pudo leer el estado del sync")
        return {
            "running": False,
            "finished": False,
            "cancelled": False,
            "done": 0,
            "total": 0,
            "new": 0,
            "reports": 0,
            "error": f"No se pudo acceder a la base: {exc}",
        }

    running = raw.get("running") == "1"
    heartbeat = float(raw.get("heartbeat") or 0)
    stale = running and time.time() - heartbeat > HEARTBEAT_STALE
    error = raw.get("error", "")
    if stale:
        running = False
        error = error or "El proceso de sincronización dejó de responder."
    return {
        "running": running,
        "finished": raw.get("finished") == "1",
        "cancelled": raw.get("cancelled") == "1",
        "done": int(raw.get("done") or 0),
        "total": int(raw.get("total") or 0),
        "new": int(raw.get("new") or 0),
        "reports": int(raw.get("reports") or 0),
        "error": error,
        "stale": stale,
    }


def _write(values: dict) -> None:
    con = _con()
    try:
        for key, value in values.items():
            db.set_state(con, f"sync:{key}", str(value))
        con.commit()
    finally:
        con.close()


def start() -> bool:
    if status()["running"]:
        return False
    _write(
        {
            "running": "1",
            "finished": "0",
            "cancelled": "0",
            "done": "0",
            "total": "0",
            "new": "0",
            "reports": "0",
            "error": "",
            "cancel": "0",
            "heartbeat": str(time.time()),
        }
    )
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--sync-worker"]
        cwd = None
    else:
        cmd = [sys.executable, "-m", "app.sync_worker"]
        cwd = str(paths.ROOT)
    kwargs = {"cwd": cwd, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen(cmd, **kwargs)
        return True
    except Exception as exc:
        logging.getLogger("correos.sync").exception("No se pudo iniciar el worker")
        _write({"running": "0", "finished": "1", "error": str(exc)})
        return False


def cancel() -> None:
    _write({"cancel": "1"})

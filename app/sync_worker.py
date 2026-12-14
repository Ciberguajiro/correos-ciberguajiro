"""Worker de sincronización. Corre en un proceso aparte del servidor web."""

import logging
import os
import time
from datetime import datetime

from . import db, mail
from .config import settings
from .logging_setup import setup_logging


def _set(con, **values) -> None:
    for key, value in values.items():
        db.set_state(con, f"sync:{key}", str(value))
    con.commit()


def main() -> None:
    setup_logging("sync")
    log = logging.getLogger("correos.sync")
    cfg = settings()
    con = db.connect(cfg.db_path)
    _set(
        con,
        running="1",
        finished="0",
        cancelled="0",
        done="0",
        total="0",
        new="0",
        reports="0",
        error="",
        pid=os.getpid(),
        started=datetime.now().isoformat(timespec="seconds"),
        heartbeat=time.time(),
    )

    def progress(done: int, total: int, new: int) -> None:
        _set(con, done=done, total=total, new=new, heartbeat=time.time())

    def cancelled() -> bool:
        return db.get_state(con, "sync:cancel") == "1"

    try:
        log.info("Sync iniciado")
        new, reports = mail.sync(cfg, progress=progress, should_cancel=cancelled)
        was_cancelled = cancelled()
        _set(
            con,
            running="0",
            finished="1",
            cancelled="1" if was_cancelled else "0",
            new=new,
            reports=reports,
            heartbeat=time.time(),
        )
        log.info("Sync terminado: %s nuevos, %s reportes", new, reports)
    except SystemExit as exc:
        _set(con, running="0", finished="1", error=str(exc), heartbeat=time.time())
        log.error("Sync sin credenciales: %s", exc)
    except Exception as exc:
        log.exception("Sync falló")
        _set(
            con,
            running="0",
            finished="1",
            error=str(exc)[:500] or exc.__class__.__name__,
            heartbeat=time.time(),
        )
    finally:
        con.close()


if __name__ == "__main__":
    main()

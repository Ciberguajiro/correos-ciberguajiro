import threading
import traceback

from . import mail
from .config import settings

_lock = threading.Lock()
_state = {
    "running": False,
    "finished": False,
    "done": 0,
    "total": 0,
    "new": 0,
    "reports": 0,
    "error": "",
}


def status() -> dict:
    return dict(_state)


def start() -> bool:
    with _lock:
        if _state["running"]:
            return False
        _state.update(
            running=True, finished=False, done=0, total=0, new=0, reports=0, error=""
        )
    threading.Thread(target=_run, daemon=True).start()
    return True


def _run() -> None:
    try:
        cfg = settings()

        def progress(done: int, total: int, new: int) -> None:
            _state.update(done=done, total=total, new=new)

        new, reports = mail.sync(cfg, progress=progress)
        _state.update(new=new, reports=reports, finished=True)
    except Exception as exc:
        traceback.print_exc()
        _state.update(error=str(exc) or exc.__class__.__name__)
    finally:
        _state["running"] = False

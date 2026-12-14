import os
import socket
import sys
import threading
import time
import webbrowser

if "--sync-worker" in sys.argv:
    from app.sync_worker import main as sync_worker_main

    sync_worker_main()
    raise SystemExit(0)

import uvicorn

from app import __version__, sync_runner
from app.logging_setup import setup_logging
from app.main import app

log = None
_lock_file = None


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait(port: int) -> None:
    for _ in range(200):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("El servidor local no respondió")


def _single_instance() -> bool:
    global _lock_file
    from app import paths

    lock_path = paths.ensure_data_dir() / "app.lock"
    handle = open(lock_path, "a+b")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    _lock_file = handle
    return True


def _run_browser(url: str, server_thread: threading.Thread) -> None:
    webbrowser.open(url)
    try:
        while server_thread.is_alive():
            server_thread.join(1)
    except KeyboardInterrupt:
        pass


def _resource(relative: str):
    from pathlib import Path

    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parent
    return root / relative


def _tray_image():
    from PIL import Image

    try:
        return Image.open(_resource("packaging/ciberguajiro-correos.png")).convert("RGBA")
    except Exception:
        log.exception("No se pudo cargar el icono; usando uno simple")
        return Image.new("RGBA", (64, 64), (15, 118, 110, 255))


def _create_tray(window, quitting: dict):
    import pystray

    def on_open(icon, item):
        try:
            window.show()
            window.restore()
        except Exception:
            log.exception("No se pudo mostrar la ventana")

    def on_quit(icon, item):
        quitting["value"] = True
        try:
            icon.stop()
        except Exception:
            log.exception("No se pudo detener la bandeja")
        try:
            window.destroy()
        except Exception:
            log.exception("No se pudo cerrar la ventana")

    menu = pystray.Menu(
        pystray.MenuItem("Abrir", on_open, default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Salir", on_quit),
    )
    return pystray.Icon("ciberguajiro-correos", _tray_image(), "CiberGuajiro Correos", menu)


def main() -> None:
    global log
    setup_logging()
    import logging

    log = logging.getLogger("correos.desktop")

    if not _single_instance():
        print("CiberGuajiro Correos ya está abierto.")
        log.info("Instancia duplicada; saliendo")
        return

    port = _free_port()
    debug = "--debug" in sys.argv
    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            # Sin consola (--windowed en Windows) sys.stdout es None y el
            # formatter de uvicorn revienta; usamos nuestro logging a archivo.
            log_config=None,
            log_level="info" if debug else "warning",
        )
    )
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    _wait(port)

    force_browser = "--browser" in sys.argv
    start_webview = None
    if not force_browser:
        try:
            import webview

            start_webview = webview
        except Exception:
            log.exception("pywebview no está disponible; usando navegador")

    try:
        if start_webview is None:
            log.warning("Modo navegador: %s", url)
            _run_browser(url, server_thread)
        else:
            window = start_webview.create_window(
                f"CiberGuajiro Correos {__version__}",
                url,
                width=1200,
                height=850,
                min_size=(900, 600),
            )
            quitting = {"value": False}
            tray = None

            def on_closing():
                if quitting["value"]:
                    return None
                # Ocultar dentro del handler de cierre puede bloquear GTK/WinForms.
                threading.Timer(0.05, window.hide).start()
                return False

            if "--no-tray" not in sys.argv:
                try:
                    tray = _create_tray(window, quitting)
                    tray.run_detached()
                    window.events.closing += on_closing
                    log.info("Bandeja del sistema iniciada")
                except Exception:
                    log.exception("No se pudo iniciar la bandeja del sistema")
                    if tray is not None:
                        try:
                            tray.stop()
                        except Exception:
                            pass
                    tray = None

            try:
                start_webview.start(
                    gui="gtk" if sys.platform.startswith("linux") else None,
                    debug=debug,
                )
            except Exception:
                log.exception("La ventana nativa falló; usando navegador")
                if tray is not None:
                    try:
                        tray.stop()
                    except Exception:
                        pass
                    tray = None
                _run_browser(url, server_thread)
            finally:
                if tray is not None:
                    try:
                        tray.stop()
                    except Exception:
                        log.exception("No se pudo detener la bandeja")
    finally:
        try:
            sync_runner.cancel()
        except Exception:
            log.exception("No se pudo cancelar el sync")
        server.should_exit = True
        server_thread.join(timeout=5)


if __name__ == "__main__":
    main()

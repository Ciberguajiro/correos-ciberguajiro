import socket
import sys
import threading
import time

import uvicorn
import webview

from app.main import app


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


def main() -> None:
    port = _free_port()
    debug = "--debug" in sys.argv
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="info" if debug else "warning",
        )
    )
    threading.Thread(target=server.run, daemon=True).start()
    _wait(port)
    webview.create_window(
        "CiberGuajiro Correos",
        f"http://127.0.0.1:{port}",
        width=1200,
        height=850,
        min_size=(900, 600),
    )
    try:
        webview.start(
            gui="gtk" if sys.platform.startswith("linux") else None,
            debug=debug,
        )
    finally:
        server.should_exit = True


if __name__ == "__main__":
    main()

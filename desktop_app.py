from __future__ import annotations

import os
import socket
import sys
import threading
import time
from pathlib import Path

import webview

BASE_DIR = Path(__file__).resolve().parent
BACKEND_DIR = BASE_DIR / "backend"
HOST = "127.0.0.1"
PORT = int(os.environ.get("MIA_PORT") or "8765")
URL = f"http://{HOST}:{PORT}/"


def _port_open() -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=0.4):
            return True
    except OSError:
        return False


def _run_server() -> None:
    if _port_open():
        return
    os.chdir(str(BASE_DIR))
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    sys.argv = [str(BACKEND_DIR / "server.py")]
    import server  # type: ignore

    if hasattr(server, "main"):
        server.main()


def main() -> None:
    t = threading.Thread(target=_run_server, daemon=True)
    t.start()
    for _ in range(100):
        if _port_open():
            break
        time.sleep(0.05)

    webview.create_window(
        title="Mia",
        url=URL,
        width=1180,
        height=760,
        min_size=(920, 600),
    )
    webview.start(debug=False)


if __name__ == "__main__":
    main()

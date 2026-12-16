from __future__ import annotations

import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SERVER_SCRIPT = BASE_DIR / "backend" / "server.py"
DESKTOP_SCRIPT = BASE_DIR / "desktop_app.py"


def is_server_alive() -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8765/health", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def ensure_server_running() -> None:
    if is_server_alive():
        return
    subprocess.Popen(
        [sys.executable, str(SERVER_SCRIPT)],
        cwd=str(BASE_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def main() -> None:
    ensure_server_running()
    try:
        import rumps

        class MiaMenuBar(rumps.App):
            def __init__(self) -> None:
                super().__init__("Mia", quit_button="Keluar")
                self.menu = ["Buka Jendela", "Cek Status Server"]

            @rumps.clicked("Buka Jendela")
            def on_open(self, _) -> None:
                ensure_server_running()
                if DESKTOP_SCRIPT.exists():
                    subprocess.Popen(
                        [sys.executable, str(DESKTOP_SCRIPT)],
                        cwd=str(BASE_DIR),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )

            @rumps.clicked("Cek Status Server")
            def on_status(self, _) -> None:
                ensure_server_running()
                rumps.notification("Mia Assistant", "Server Aktif", "127.0.0.1:8765 siap mencari file.")

        MiaMenuBar().run()
    except ImportError:
        while True:
            ensure_server_running()
            time.sleep(10)


if __name__ == "__main__":
    main()

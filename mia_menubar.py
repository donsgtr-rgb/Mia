#!/usr/bin/env python3
"""
Mia di menu bar macOS.

- Ikon "Mia" tetap ada di menu bar walau tab/window browser ditutup.
- Menjalankan server.py (kalau belum jalan) dan membuka Mia dengan sekali klik.
- Port dideteksi otomatis dari proses server, jadi tidak perlu diisi manual.

Jalankan:   pip3 install rumps   lalu   python3 mia_menubar.py
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import rumps

# ===================== PENGATURAN =====================
# Lokasi server.py yang ingin dijalankan (ganti kalau Anda memakai salinan lain):
SERVER_PATH = Path.home() / "Projects" / "mac-assistant" / "backend" / "server.py"

# Python untuk menjalankan server. None = otomatis (pakai venv di folder server kalau ada,
# kalau tidak ada pakai Python yang menjalankan skrip ini).
PYTHON = None

# True  = Mia dibuka sebagai window ala aplikasi (Google Chrome --app), kalau Chrome ada.
# False = Mia dibuka di tab browser default.
OPEN_AS_APP_WINDOW = True

# Jalankan server otomatis begitu menu bar app dibuka?
START_SERVER_ON_LAUNCH = True
# ======================================================

LOG_FILE = Path.home() / "Library" / "Logs" / "MiaMenuBar.log"
CHROME = Path("/Applications/Google Chrome.app")


def run(cmd, timeout=5):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return ""


def find_python(server_dir: Path) -> str:
    if PYTHON:
        return PYTHON
    for base in (server_dir, server_dir.parent):
        for name in ("venv", ".venv", "env"):
            cand = base / name / "bin" / "python"
            if cand.exists():
                return str(cand)
    return sys.executable


def descendants(pid: int):
    """pid + semua proses anak (uvicorn --reload dsb. membuat proses anak)."""
    result, queue = [pid], [pid]
    while queue:
        cur = queue.pop()
        for line in run(["pgrep", "-P", str(cur)]).split():
            if line.isdigit():
                result.append(int(line))
                queue.append(int(line))
    return result


def listening_port(pid: int):
    """Port TCP yang sedang di-listen oleh pid atau anak-anaknya (None jika belum ada)."""
    ports = []
    for p in descendants(pid):
        out = run(["lsof", "-nP", "-a", "-p", str(p), "-iTCP", "-sTCP:LISTEN", "-Fn"])
        for line in out.splitlines():
            m = re.match(r"n.*:(\d+)$", line)
            if m:
                ports.append(int(m.group(1)))
    return min(ports) if ports else None


def proc_cwd(pid: int):
    out = run(["lsof", "-nP", "-a", "-d", "cwd", "-p", str(pid), "-Fn"])
    for line in out.splitlines():
        if line.startswith("n"):
            return line[1:]
    return None


def find_running_server(server_dir: Path):
    """Cari server.py yang sudah jalan DARI FOLDER YANG SAMA (jadi tidak salah ambil salinan lain)."""
    for line in run(["pgrep", "-f", "server.py"]).split():
        if not line.isdigit():
            continue
        pid = int(line)
        if pid == os.getpid():
            continue
        cwd = proc_cwd(pid)
        if cwd and Path(cwd).resolve() == server_dir.resolve() and listening_port(pid):
            return pid
    return None


class MiaMenuBar(rumps.App):
    def __init__(self):
        super().__init__("Mia", title="○ Mia", quit_button=None)
        self.server_dir = SERVER_PATH.parent
        self.proc = None          # proses yang kita mulai sendiri
        self.pid = None           # pid server yang sedang dipantau (bisa milik kita atau yang sudah jalan)
        self.port = None
        self.starting = False
        self.we_started = False

        self.m_open = rumps.MenuItem("Buka Mia", callback=self.on_open)
        self.m_status = rumps.MenuItem("Server: berhenti")
        self.m_status.set_callback(None)
        self.m_toggle = rumps.MenuItem("Mulai Server", callback=self.on_toggle)
        self.m_log = rumps.MenuItem("Lihat Log", callback=self.on_log)
        self.m_quit = rumps.MenuItem("Keluar", callback=self.on_quit)
        self.menu = [self.m_open, None, self.m_status, self.m_toggle, self.m_log, None, self.m_quit]

        self.timer = rumps.Timer(self.refresh, 3)
        self.timer.start()
        if START_SERVER_ON_LAUNCH:
            threading.Thread(target=self.ensure_server, daemon=True).start()

    # ---------- status ----------
    def refresh(self, _=None):
        alive = False
        if self.proc is not None and self.proc.poll() is None:
            self.pid = self.proc.pid
            alive = True
        elif self.pid and run(["ps", "-p", str(self.pid), "-o", "pid="]).strip():
            alive = True
        else:
            self.pid = find_running_server(self.server_dir)
            alive = self.pid is not None

        self.port = listening_port(self.pid) if (alive and self.pid) else None
        if self.starting:
            self.title, self.m_status.title = "◐ Mia", "Server: memulai…"
            self.m_toggle.title = "Mulai Server"
        elif self.port:
            self.title, self.m_status.title = "● Mia", f"Server: jalan (port {self.port})"
            self.m_toggle.title = "Hentikan Server"
        elif alive:
            self.title, self.m_status.title = "◐ Mia", "Server: menyiapkan…"
            self.m_toggle.title = "Hentikan Server"
        else:
            self.title, self.m_status.title = "○ Mia", "Server: berhenti"
            self.m_toggle.title = "Mulai Server"

    # ---------- server ----------
    def ensure_server(self):
        """Pastikan server jalan; kembalikan port atau None."""
        if self.starting:
            return self.wait_port(30)
        existing = find_running_server(self.server_dir)
        if existing:
            self.pid = existing
            return listening_port(existing)
        if not SERVER_PATH.exists():
            self.notify("File tidak ditemukan", f"{SERVER_PATH}\nUbah SERVER_PATH di mia_menubar.py")
            return None
        self.starting = True
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            log = open(LOG_FILE, "ab", buffering=0)
            log.write(f"\n--- start {time.strftime('%F %T')} ---\n".encode())
            self.proc = subprocess.Popen(
                [find_python(self.server_dir), str(SERVER_PATH)],
                cwd=str(self.server_dir), stdout=log, stderr=log,
                start_new_session=True,
            )
            self.we_started, self.pid = True, self.proc.pid
            port = self.wait_port(30)
            if port:
                self.notify("Mia siap", f"Berjalan di port {port}")
            else:
                self.notify("Server gagal jalan", "Klik 'Lihat Log' untuk detailnya")
            return port
        finally:
            self.starting = False

    def wait_port(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if self.proc is not None and self.proc.poll() is not None:
                return None  # proses langsung mati
            if self.pid:
                port = listening_port(self.pid)
                if port:
                    return port
            time.sleep(0.5)
        return None

    def stop_server(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
            except Exception:
                self.proc.terminate()
        elif self.pid:
            for p in descendants(self.pid):
                try:
                    os.kill(p, signal.SIGTERM)
                except Exception:
                    pass
        self.proc, self.pid, self.port, self.we_started = None, None, None, False

    # ---------- aksi menu ----------
    def on_open(self, _):
        def work():
            port = self.port or self.ensure_server()
            if not port:
                return
            url = f"http://localhost:{port}"
            if OPEN_AS_APP_WINDOW and CHROME.exists():
                subprocess.Popen(["open", "-na", "Google Chrome", "--args", f"--app={url}"])
            else:
                webbrowser.open(url)
        threading.Thread(target=work, daemon=True).start()

    def on_toggle(self, _):
        if self.pid and (self.port or self.proc):
            self.stop_server()
        else:
            threading.Thread(target=self.ensure_server, daemon=True).start()

    def on_log(self, _):
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        LOG_FILE.touch(exist_ok=True)
        subprocess.Popen(["open", "-a", "Console", str(LOG_FILE)])

    def on_quit(self, _):
        if self.we_started:
            self.stop_server()
        rumps.quit_application()

    def notify(self, subtitle, message):
        try:
            rumps.notification("Mia", subtitle, message)
        except Exception:
            pass


def hide_dock_icon():
    """Sembunyikan ikon roket Python di Dock; hanya ikon menu bar yang tampil."""
    try:
        from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
        NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    except Exception:
        pass


if __name__ == "__main__":
    if sys.platform != "darwin":
        sys.exit("Skrip ini hanya untuk macOS.")
    hide_dock_icon()
    MiaMenuBar().run()

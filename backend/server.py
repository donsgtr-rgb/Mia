from __future__ import annotations

from pathlib import Path
import sys as _mia_sys
if str(Path(__file__).resolve().parent.parent) not in _mia_sys.path:
    _mia_sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gemini_chat import handle_chat_payload, set_stream
from image_provider import ImageProviderError, generate_image
import base64
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import uuid
import urllib.request
from xml.etree import ElementTree
import urllib.parse
import time
from datetime import datetime as _backup_dt
import tempfile
import threading
import urllib.error
import wave
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote

BASE_DIR = Path(__file__).resolve().parent.parent
UI_FILE = BASE_DIR / "ui" / "index.html"
ASSETS_DIR = BASE_DIR / "assets"
GENERATED_IMAGE_DIR = ASSETS_DIR / "generated"
TTS_CACHE_DIR = Path(tempfile.gettempdir()) / "mia_tts_cache"
DB_PATH = Path(os.path.expanduser("~/.local/share/mia_assistant/mia_memory.db"))
HOST = "127.0.0.1"
PORT = 8765

# Riwayat chat (thread) dari UI disimpan di file JSON, terpisah dari database memori.
HISTORY_PATH = Path(os.path.expanduser("~/.local/share/mia_assistant/mia_chat_history.json"))
HISTORY_MAX_BYTES = 20 * 1024 * 1024
_HISTORY_LOCK = threading.Lock()

DEFAULT_GEMINI_API_KEY = ""  # isi lewat .env atau environment variable
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or DEFAULT_GEMINI_API_KEY).strip()
GEMINI_MODEL = (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
GEMINI_TTS_MODEL = (os.environ.get("GEMINI_TTS_MODEL") or "gemini-3.8-flash-lite-tts").strip()
GEMINI_BASE_URLS = [u.strip() for u in (os.environ.get("GEMINI_BASE_URL") or "").split(",") if u.strip()] or [
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
]

GEMINI_VOICES = [
    {"id": "Kore", "label": "Kore — Natural (Gemini)"},
    {"id": "Aoede", "label": "Aoede — Ekspresif (Gemini)"},
    {"id": "Leda", "label": "Leda — Tenang & Jelas (Gemini)"},
    {"id": "Puck", "label": "Puck — Ceria & Ringan (Gemini)"},
    {"id": "Fenrir", "label": "Fenrir — Tegas (Gemini)"},
    {"id": "Charon", "label": "Charon — Dalam & Tenang (Gemini)"},
    {"id": "Zephyr", "label": "Zephyr — Cerah (Gemini)"},
]

CHARACTER_VOICES = [
    {"id": "mia_ceria", "label": "Mia Ceria", "desc": "Hangat dan ceria, seperti teman dekat",
     "voice": "Leda", "rate": 196,
     "style": "Ceria, hangat, dan bersemangat seperti teman dekat. Bahasa Indonesia santai dengan logat Jakarta."},
    {"id": "kakak_lembut", "label": "Kakak Lembut", "desc": "Pelan, menenangkan, sabar",
     "voice": "Vindemiatrix", "rate": 166,
     "style": "Lembut dan menenangkan, tempo pelan, seperti kakak yang sabar. Bahasa Indonesia baku yang ramah."},
    {"id": "profesional", "label": "Profesional", "desc": "Tegas, jelas, seperti pembawa berita",
     "voice": "Kore", "rate": 182,
     "style": "Tegas, jelas, dan profesional seperti pembawa berita. Artikulasi bahasa Indonesia baku."},
    {"id": "mas_santai", "label": "Mas Santai", "desc": "Ramah, santai, logat Jawa ringan",
     "voice": "Achird", "rate": 178,
     "style": "Santai dan ramah, logat Jawa Tengah yang ringan, sesekali terdengar tersenyum."},
    {"id": "pak_dosen", "label": "Pak Dosen", "desc": "Dalam, tenang, berwibawa",
     "voice": "Charon", "rate": 170,
     "style": "Suara dalam, tenang, dan berwibawa seperti dosen senior yang menjelaskan dengan sabar."},
    {"id": "si_semangat", "label": "Si Semangat", "desc": "Energik seperti MC acara",
     "voice": "Fenrir", "rate": 206,
     "style": "Sangat bersemangat dan energik seperti MC acara. Tempo cepat, intonasi naik-turun jelas."},
    {"id": "narator_malam", "label": "Narator Malam", "desc": "Tenang, lembut, seperti pembaca cerita",
     "voice": "Achernar", "rate": 160,
     "style": "Sangat lembut dan tenang, tempo pelan seperti narator yang membacakan cerita pengantar tidur. Bahasa Indonesia baku."},
    {"id": "teman_curhat", "label": "Teman Curhat", "desc": "Hangat, empatik, pendengar yang baik",
     "voice": "Sulafat", "rate": 172,
     "style": "Hangat dan empatik seperti sahabat yang mendengarkan dengan tulus. Nada lembut, tidak terburu-buru."},
    {"id": "asisten_riset", "label": "Asisten Riset", "desc": "Jelas, runtut, berpengetahuan",
     "voice": "Sadaltager", "rate": 184,
     "style": "Jelas, runtut, dan meyakinkan seperti peneliti yang menjelaskan temuan. Artikulasi bahasa Indonesia baku."},
    {"id": "kapten_tegas", "label": "Kapten Tegas", "desc": "Singkat, tegas, memberi arahan",
     "voice": "Orus", "rate": 190,
     "style": "Tegas dan lugas seperti kapten yang memberi arahan. Kalimat pendek, percaya diri, tanpa basa-basi."},
    {"id": "kakek_bijak", "label": "Kakek Bijak", "desc": "Pelan, dewasa, penuh kebijaksanaan",
     "voice": "Gacrux", "rate": 158,
     "style": "Dewasa dan bijak seperti kakek yang bercerita. Tempo pelan, sedikit berat, penuh kehangatan."},
    {"id": "duta_halus", "label": "Duta Halus", "desc": "Sopan, halus, mengalir",
     "voice": "Algieba", "rate": 176,
     "style": "Halus, sopan, dan mengalir seperti pembawa acara resmi yang ramah. Bahasa Indonesia baku yang santun."},
]
CHARACTER_BY_ID = {c["id"]: c for c in CHARACTER_VOICES}
LEGACY_VOICE_ALIASES = {
    "id_natural": "profesional", "id_soft": "kakak_lembut", "id_bright": "mia_ceria",
    "en_natural": "profesional", "en_warm": "kakak_lembut", "en_clear": "profesional",
}

SKIP_DIRS = {
    "Library", ".Trash", ".git", ".svn", ".hg", "node_modules", "__pycache__",
    ".venv", "venv", "env", "Caches", "Containers", "Group Containers", "CloudStorage",
}

NOISE_WORDS = {
    "bisa", "boleh", "tolong", "dong", "ya", "nih", "saya", "aku", "gue", "gw",
    "cari", "carikan", "temukan", "cek", "lihat", "daftar", "tampilkan",
    "baca", "bacakan", "ringkas", "ringkaskan", "bantu", "tentang",
    "file", "berkas", "dokumen", "ppt", "pptx", "word", "doc", "docx",
    "pdf", "excel", "xls", "xlsx", "terbaru", "recent", "latest",
    "yang", "di", "ke", "dari", "semua", "seluruh", "folder", "direktori",
    "user", "akun", "lokal", "mac", "ini", "itu", "baru", "dibuat",
    "diubah", "terakhir", "paling",
}

READABLE_EXTS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml",
    ".xml", ".html", ".htm", ".py", ".js", ".ts", ".jsx", ".tsx", ".css",
    ".sh", ".sql", ".log", ".ini", ".toml", ".rtf",
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}


def get_db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_profile (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS indexed_files (
            path TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            ext TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            modified_at TEXT NOT NULL,
            mtime REAL NOT NULL,
            snippet TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def remember_user_facts(prompt_text: str) -> None:
    text = (prompt_text or "").strip()
    if not text:
        return
    now = datetime.now().isoformat(timespec="seconds")
    conn = get_db()
    patterns = [
        r"\bnama\s+(?:saya|aku|gue|gw)\s+(?:adalah\s+)?([A-Za-z][A-Za-z0-9 .'-]{1,40})",
        r"\bpanggil\s+(?:saya|aku|gue|gw)\s+([A-Za-z][A-Za-z0-9 .'-]{1,40})",
        r"\bi'?m\s+([A-Za-z][A-Za-z0-9 .'-]{1,30})",
        r"\bmy\s+name\s+is\s+([A-Za-z][A-Za-z0-9 .'-]{1,40})",
    ]
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            raw_name = re.split(r"[,.;!?\n]|\b(?:dan|yang|di|dari|saya|aku)\b", m.group(1).strip(), maxsplit=1)[0].strip()
            if raw_name:
                conn.execute(
                    "INSERT INTO user_profile(key, value, updated_at) VALUES(?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    ("name", raw_name, now),
                )
    conn.commit()
    conn.close()


def save_chat_turn(role: str, content: str) -> None:
    clean = (content or "").strip()
    if not clean:
        return
    now = datetime.now().isoformat(timespec="seconds")
    conn = get_db()
    conn.execute(
        "INSERT INTO chat_history(role, content, created_at) VALUES(?, ?, ?)",
        (role, clean[:4000], now),
    )
    conn.commit()
    conn.close()


def get_memory_context(limit: int = 8) -> str:
    conn = get_db()
    prof_rows = conn.execute("SELECT key, value FROM user_profile").fetchall()
    chat_rows = conn.execute(
        "SELECT role, content FROM chat_history ORDER BY id DESC LIMIT ?",
        (max(1, limit),),
    ).fetchall()
    conn.close()

    lines: List[str] = []
    if prof_rows:
        facts = ", ".join(f"{r['key']}: {r['value']}" for r in prof_rows)
        lines.append(f"[Memori Profil Pengguna] {facts}")
    if chat_rows:
        ordered = list(reversed(chat_rows))
        hist = "\n".join(f"- {r['role']}: {r['content'][:300]}" for r in ordered)
        lines.append(f"[Riwayat Chat Terbaru]\n{hist}")
    return "\n\n".join(lines)


def sync_file_index(root_dir: str = "~", max_files: int = 2500) -> int:
    base_path = Path(os.path.expanduser(root_dir or "~")).resolve()
    if not base_path.exists():
        return 0
    conn = get_db()
    indexed = 0
    for current_root, dirs, files in os.walk(base_path, topdown=True, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".DS_Store")]
        for fname in files:
            if fname.startswith("."):
                continue
            full_path = Path(current_root) / fname
            try:
                st = full_path.stat()
            except OSError:
                continue
            ext = full_path.suffix.lower()
            snippet = ""
            if ext in READABLE_EXTS and st.st_size <= 500_000:
                try:
                    snippet = full_path.read_text(encoding="utf-8", errors="ignore")[:1500]
                except Exception:
                    snippet = ""
            conn.execute(
                "INSERT INTO indexed_files(path, name, ext, size_bytes, modified_at, mtime, snippet) "
                "VALUES(?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(path) DO UPDATE SET name=excluded.name, ext=excluded.ext, "
                "size_bytes=excluded.size_bytes, modified_at=excluded.modified_at, "
                "mtime=excluded.mtime, snippet=excluded.snippet",
                (
                    str(full_path),
                    fname,
                    ext,
                    st.st_size,
                    datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    st.st_mtime,
                    snippet,
                ),
            )
            indexed += 1
            if indexed >= max_files:
                break
        if indexed >= max_files:
            break
    conn.commit()
    conn.close()
    return indexed


def get_mac_cpu_usage() -> Dict:
    cores = os.cpu_count() or 1
    try:
        out = subprocess.check_output(["ps", "-A", "-o", "%cpu"], text=True, timeout=4)
        total_raw = sum(float(x.strip()) for x in out.splitlines()[1:] if x.strip())
        pct = round(min(100.0, total_raw / max(1, cores)), 1)
        return {"cpu_percent": pct, "cores": cores}
    except Exception:
        return {"cpu_percent": 0.0, "cores": cores}


def get_mac_storage_info() -> Dict:
    usage = shutil.disk_usage("/")
    total_gb = round(usage.total / (1024 ** 3), 1)
    used_gb = round(usage.used / (1024 ** 3), 1)
    free_gb = round(usage.free / (1024 ** 3), 1)
    used_pct = round((usage.used / usage.total) * 100, 1) if usage.total else 0.0
    return {
        "total_gb": total_gb,
        "used_gb": used_gb,
        "free_gb": free_gb,
        "used_percent": used_pct,
    }


_WIFI = {"data": None, "at": 0.0, "busy": False}


def _read_wifi() -> None:
    try:
        out = subprocess.check_output(
            ["system_profiler", "SPAirPortDataType", "-json"], text=True, timeout=20)
        info = {"connected": False, "ssid": "", "signal_dbm": None}
        for block in json.loads(out).get("SPAirPortDataType", []):
            for iface in block.get("spairport_airport_interfaces", []):
                net = iface.get("spairport_current_network_information")
                if not net:
                    continue
                name = str(net.get("_name") or "")
                signal = re.match(r"\s*(-?\d+)\s*dBm", str(net.get("spairport_signal_noise") or ""))
                info = {
                    "connected": True,
                    "ssid": "" if "redacted" in name.lower() else name,
                    "signal_dbm": int(signal.group(1)) if signal else None,
                }
                break
            if info["connected"]:
                break
        _WIFI["data"] = info
    except Exception as exc:
        print("[wifi] gagal dibaca: %s" % exc)
    finally:
        _WIFI["busy"] = False


def get_wifi_info() -> Optional[Dict]:
    """Nilai terakhir langsung dikembalikan; pembacaan baru (lambat) berjalan di belakang."""
    if not _WIFI["busy"] and time.time() - _WIFI["at"] > 20:
        _WIFI.update(busy=True, at=time.time())
        threading.Thread(target=_read_wifi, daemon=True).start()
    return _WIFI["data"]


_SPOTIFY_STATE = """
if application "Spotify" is not running then return "closed"
tell application "Spotify"
    if player state is stopped then return "stopped"
    set t to current track
    set art to ""
    try
        set art to artwork url of t
    end try
    return (player state as text) & linefeed & (name of t) & linefeed & (artist of t) & linefeed & (duration of t) & linefeed & (player position) & linefeed & art
end tell
"""

_SPOTIFY_ACTIONS = {"playpause": "playpause", "next": "next track", "prev": "previous track"}


def _osascript(script: str, *args: str) -> Tuple[bool, str]:
    try:
        # encoding wajib eksplisit: dibuka sebagai .app, Python bisa memakai ASCII dan gagal pada judul non-ASCII
        result = subprocess.run(["osascript", "-e", script, *args], capture_output=True, encoding="utf-8", errors="replace", timeout=8)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if result.returncode != 0:
        err = result.stderr.strip()
        if "-1743" in err:
            err = "Izinkan kontrol Spotify di Privacy & Security > Automation."
        return False, err or "Spotify tidak merespons."
    return True, result.stdout.rstrip("\n")


def get_spotify_state() -> Dict:
    ok, out = _osascript(_SPOTIFY_STATE)
    if not ok:
        return {"ok": False, "error": out}
    lines = out.split("\n")
    if len(lines) < 5:
        return {"ok": True, "state": lines[0] or "closed"}

    def num(text: str) -> float:
        try:
            return float(text.replace(",", "."))  # format angka Indonesia memakai koma
        except ValueError:
            return 0.0

    art = lines[5] if len(lines) > 5 else ""
    return {
        "ok": True, "state": lines[0], "title": lines[1], "artist": lines[2],
        "duration": num(lines[3]) / 1000, "position": num(lines[4]),
        "artwork": art if art.startswith("https://") else "",
    }


def control_spotify(body: Dict) -> Tuple[int, Dict]:
    action = str(body.get("action") or "")
    if action == "search":
        query = str(body.get("query") or "").strip()[:100]
        if not query:
            return 400, {"error": "Kata kunci kosong."}
        subprocess.run(["open", "spotify:search:" + urllib.parse.quote(query)], timeout=10)
        return 200, {"ok": True}
    if action == "seek":
        try:
            seconds = max(0, int(float(body.get("position"))))
        except (TypeError, ValueError):
            return 400, {"error": "Posisi tidak valid."}
        command = "set player position to %d" % seconds
    elif action in _SPOTIFY_ACTIONS:
        command = _SPOTIFY_ACTIONS[action]
    else:
        return 400, {"error": "Perintah tidak dikenal."}
    ok, out = _osascript('tell application "Spotify" to ' + command)
    return (200, {"ok": True}) if ok else (500, {"error": out})


_WEATHER_CODES = {0: "cerah", 1: "cerah berawan", 2: "berawan sebagian", 3: "mendung", 45: "berkabut", 48: "berkabut",
                  51: "gerimis ringan", 53: "gerimis", 55: "gerimis lebat", 61: "hujan ringan", 63: "hujan sedang", 65: "hujan lebat",
                  80: "hujan lokal ringan", 81: "hujan lokal", 82: "hujan lokal lebat", 95: "badai petir", 96: "badai petir", 99: "badai petir"}


def _web_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "MiaAssistant/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        return resp.read(2_000_000)


def get_brief(lat: str, lon: str) -> Dict:
    """Cuaca (Open-Meteo) dan pencarian yang sedang tren di Indonesia (Google Trends)."""
    out: Dict = {"weather": None, "trends": [], "place": "lokasi Anda", "approximate": False}
    try:
        try:
            la, lo = float(lat), float(lon)
        except (TypeError, ValueError):
            # Izin lokasi tidak tersedia: perkirakan dari alamat IP
            ip = json.loads(_web_get("https://ipapi.co/json/"))
            la, lo = float(ip["latitude"]), float(ip["longitude"])
            out.update(place=str(ip.get("city") or "sekitar Anda"), approximate=True)
        data = json.loads(_web_get(
            "https://api.open-meteo.com/v1/forecast?latitude=%.4f&longitude=%.4f&timezone=auto&forecast_days=1"
            "&current=temperature_2m,weather_code&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max" % (la, lo)))
        now, day = data["current"], data["daily"]
        out["weather"] = {
            "condition": _WEATHER_CODES.get(now["weather_code"], "tidak menentu"),
            "temp": now["temperature_2m"], "max": day["temperature_2m_max"][0], "min": day["temperature_2m_min"][0],
            "rain": day["precipitation_probability_max"][0],
        }
    except Exception as exc:
        print("[brief] cuaca gagal: %s" % exc)
    try:
        root = ElementTree.fromstring(_web_get("https://trends.google.com/trending/rss?geo=ID"))
        out["trends"] = [t.strip() for t in (item.findtext("title") for item in root.iter("item")) if t][:6]
    except Exception as exc:
        print("[brief] tren gagal: %s" % exc)
    return out


def set_volume(body: Dict) -> Tuple[int, Dict]:
    try:
        if "level" in body:
            script = "set volume output volume %d" % max(0, min(100, int(body["level"])))
        else:
            script = "set volume output volume ((output volume of (get volume settings)) + %d)" % max(-30, min(30, int(body["delta"])))
    except (KeyError, TypeError, ValueError):
        return 400, {"error": "Volume tidak valid."}
    ok, out = _osascript(script + "\nreturn output volume of (get volume settings)")
    return (200, {"volume": out}) if ok else (500, {"error": out})


def get_system_snapshot() -> Dict:
    cpu = get_mac_cpu_usage()
    storage = get_mac_storage_info()
    summary = (
        f"CPU: {cpu['cpu_percent']}% ({cpu['cores']} core) · "
        f"Storage: {storage['used_gb']}/{storage['total_gb']} GB ({storage['used_percent']}% terpakai, sisa {storage['free_gb']} GB)"
    )
    return {
        "ok": True,
        "cpu": cpu,
        "storage": storage,
        "wifi": get_wifi_info(),
        "summary": summary,
    }


def list_macos_voices() -> List[Dict]:
    try:
        out = (_ for _ in ()).throw(RuntimeError("Suara lokal macOS dinonaktifkan; hanya Gemini TTS"))
    except Exception:
        return []
    voices: List[Dict] = []
    for raw_line in out.splitlines():
        line = raw_line.strip()
        if not line or "#" not in line:
            continue
        left, desc = line.split("#", 1)
        parts = left.strip().split()
        locale_part = parts[-1] if parts else ""
        name_part = left.strip()[: len(left.strip()) - len(locale_part)].strip()
        if name_part:
            voices.append({
                "name": name_part,
                "locale": locale_part.replace("_", "-"),
                "description": desc.strip(),
            })
    return voices


def looks_english(text: str) -> bool:
    t = (text or "").lower()
    indonesian_markers = {
        "halo", "yang", "dan", "ini", "itu", "saya", "kamu", "anda", "bisa",
        "tidak", "ada", "untuk", "dengan", "dari", "ke", "di", "file", "berkas",
        "terbaru", "suara", "asisten", "tolong", "apa", "kabar", "hari", "kerja",
    }
    words = re.findall(r"[a-z']+", t)
    if not words:
        return False
    id_hits = sum(1 for w in words if w in indonesian_markers)
    return id_hits == 0 and len(words) >= 2


def resolve_voice_target(requested: str, text: str) -> str:
    voices = list_macos_voices()
    names = [v["name"] for v in voices]
    if not names:
        return "Damayanti"

    req = (requested or "").strip()
    if req.lower().startswith("macos:"):
        req = req.split(":", 1)[1].strip()

    for n in names:
        if req and n.lower() == req.lower():
            return n
    for n in names:
        if req and req.lower() in n.lower():
            return n

    if looks_english(text):
        en = [v["name"] for v in voices if v["locale"].lower().startswith("en")]
        if en:
            return "Samantha" if "Samantha" in en else en[0]
    idv = [v["name"] for v in voices if v["locale"].lower().startswith("id")]
    return idv[0] if idv else "Damayanti"


LAST_TTS_ERROR = ""


def _pcm_to_wav(pcm: bytes, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def synthesize_gemini_speech(text: str, voice_name: str, style: str = "") -> Tuple[Optional[bytes], str, str]:
    global GEMINI_API_KEY
    _env_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if _env_key:
        GEMINI_API_KEY = _env_key
    global LAST_TTS_ERROR
    if not GEMINI_API_KEY:
        LAST_TTS_ERROR = "GEMINI_API_KEY belum diisi"
        print("[tts] GEMINI_API_KEY kosong -> pakai suara macOS")
        return None, "audio/wav", voice_name

    clean_voice = (voice_name or "Kore").strip()
    models_to_try = []
    for m in (GEMINI_TTS_MODEL, "gemini-3.8-flash-tts"):
        if m and m not in models_to_try:
            models_to_try.append(m)

    attempts = [True, False] if style else [False]
    urls = [t.format(model=m) for m in models_to_try for t in GEMINI_BASE_URLS]
    for url in urls:
        m = url.split("/models/")[-1].split(":")[0]
        host = url.split("/")[2]
        for with_style in attempts:
            part: Dict = {"text": text}
            if with_style:
                part["speech_metadata"] = {"style": style}
            payload = {
                "contents": [{"role": "user", "parts": [part]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": clean_voice}}},
                },
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_API_KEY},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                candidates = data.get("candidates") or []
                parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
                for p in parts:
                    if not isinstance(p, dict):
                        continue
                    inline = p.get("inlineData") or p.get("inline_data") or {}
                    b64 = inline.get("data")
                    mime = inline.get("mimeType") or inline.get("mime_type") or "audio/wav"
                    if b64:
                        raw = base64.b64decode(b64)
                        if mime.lower().startswith("audio/l16"):
                            m_rate = re.search(r"rate=(\d+)", mime)
                            raw = _pcm_to_wav(raw, int(m_rate.group(1)) if m_rate else 24000)
                            mime = "audio/wav"
                        return raw, mime, f"Gemini:{clean_voice}"
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="ignore")[:200]
                LAST_TTS_ERROR = f"{host} {m} HTTP {exc.code}: {detail[:120]}"
                print(f"[tts] {host} {m} HTTP {exc.code} (style={with_style}): {detail}")
                if exc.code in (401, 403, 404):
                    break
            except Exception as exc:
                LAST_TTS_ERROR = f"{host} {m} gagal: {exc}"
                print(f"[tts] {host} {m} gagal: {exc}")

    return None, "audio/wav", clean_voice


def synthesize_macos_voice_wav(text: str, requested_voice: str = "", rate_wpm: int = 185):
    return None, "audio/wav", ""


def synthesize_speech_bytes(text: str, voice_choice: str = "mia_ceria", rate_wpm: int = 185) -> Tuple[Optional[bytes], str, str]:
    clean = re.sub(r"\s+", " ", (text or "")).strip()[:500]
    if not clean:
        return None, "audio/wav", ""

    choice = (voice_choice or "mia_ceria").strip()
    key = LEGACY_VOICE_ALIASES.get(choice.lower(), choice.lower())
    if key not in CHARACTER_BY_ID:
        slug = re.sub(r"[\s\-]+", "_", key)  # "Pak Dosen" -> "pak_dosen"
        if slug in CHARACTER_BY_ID:
            key = slug
        else:
            key = next((c["id"] for c in CHARACTER_VOICES if c["label"].lower() == choice.lower()), key)
    char = CHARACTER_BY_ID.get(key)
    raw_voices = {v["id"].lower(): v["id"] for v in GEMINI_VOICES} if "GEMINI_VOICES" in globals() else {}

    if char:
        gem_voice = char.get("voice") or "Leda"
        style = char.get("style") or ""
    else:
        gem_voice = raw_voices.get(key) or (GEMINI_VOICES[0]["id"] if "GEMINI_VOICES" in globals() and GEMINI_VOICES else "Leda")
        style = ""

    g_bytes, mime, label = synthesize_gemini_speech(clean, gem_voice, style)
    if g_bytes:
        return g_bytes, mime, label
    return None, mime or "audio/wav", label or ""


def is_recent_file_prompt(prompt_text: str) -> bool:
    t = (prompt_text or "").lower().strip()
    if not t:
        return False
    has_file = bool(
        re.search(
            r"\b(file|berkas|dokumen|presentasi|slide|powerpoint|word|excel|pdf|pptx|ppt|xlsx|xls|docx|doc|txt|csv|md|gambar|foto|png|jpg|jpeg|webp|video|mp4|mov|zip|rar|7z|folder|py|js|ts|json)\b",
            t,
        )
    )
    has_recent = bool(
        re.search(
            r"\b(terbaru|recent|latest|baru\s+dibuat|baru\s+diubah|terakhir|paling\s+baru)\b",
            t,
        )
    )
    has_search = bool(
        re.search(
            r"\b(cari|carikan|temukan|cek|lihat|daftar|tampilkan|search|find|buka)\b",
            t,
        )
    )
    return (
        "file terbaru" in t
        or "berkas terbaru" in t
        or "recent files" in t
        or (has_search and has_file)
        or (has_file and has_recent)
    )


def extract_target_dir(prompt_text: str) -> str:
    t = (prompt_text or "").strip()
    m_path = re.search(r"(~(?:/[^\s]+)?|/Users/[^\s]+)", t)
    if m_path:
        return os.path.expanduser(m_path.group(1))
    m_dir = re.search(
        r"\b(?:di|folder)\s+(downloads|documents|desktop|pictures|music|movies)\b",
        t.lower(),
    )
    if m_dir:
        return os.path.expanduser(f"~/{m_dir.group(1).capitalize()}")
    return os.path.expanduser("~")


def extract_file_keyword(prompt_text: str) -> str:
    t = (prompt_text or "").lower()
    t = re.sub(r"(~(?:/[^\s]+)?|/users/[^\s]+)", " ", t)
    t = re.sub(r"[^a-z0-9._-]+", " ", t)
    words = [w.lstrip(".") for w in t.split() if len(w.lstrip(".")) >= 2 and w.lstrip(".") not in NOISE_WORDS]
    return " ".join(words).strip()


def search_local_files(
    keyword: str = "",
    root_dir: str = "~",
    limit: int = 12,
    recent_only: bool = True,
) -> List[Dict]:
    base_path = Path(os.path.expanduser(root_dir or "~")).resolve()
    if not base_path.exists():
        base_path = Path(os.path.expanduser("~"))

    raw_kw = (keyword or "").lower().strip()
    ext_map = {
        "word": [".doc", ".docx"],
        "doc": [".doc", ".docx"],
        "docx": [".docx", ".doc"],
        "pptx": [".pptx", ".ppt"],
        "ppt": [".ppt", ".pptx"],
        "powerpoint": [".pptx", ".ppt"],
        "pdf": [".pdf"],
        "excel": [".xlsx", ".xls", ".csv"],
        "xls": [".xls", ".xlsx"],
        "xlsx": [".xlsx", ".xls"],
        "gambar": [".png", ".jpg", ".jpeg", ".webp", ".gif"],
        "foto": [".png", ".jpg", ".jpeg", ".webp", ".heic"],
    }
    target_exts = ext_map.get(raw_kw.lstrip("."), [])
    if not target_exts and raw_kw.startswith("."):
        target_exts = [raw_kw]

    results: List[Tuple[float, Dict]] = []

    for current_root, dirs, files in os.walk(base_path, topdown=True, followlinks=False):
        dirs[:] = [
            d for d in dirs
            if d not in SKIP_DIRS and not d.startswith(".DS_Store")
        ]
        for fname in files:
            if fname.startswith("."):
                continue
            low_name = fname.lower()
            ext = Path(fname).suffix.lower()
            if target_exts:
                if ext not in target_exts and raw_kw not in low_name:
                    continue
            elif raw_kw and raw_kw not in low_name:
                continue

            full_path = Path(current_root) / fname
            try:
                st = full_path.stat()
            except OSError:
                continue
            mtime = st.st_mtime
            item = {
                "name": fname,
                "path": str(full_path),
                "size_bytes": st.st_size,
                "modified_at": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M"),
                "mtime": mtime,
            }
            results.append((mtime, item))

    if recent_only:
        results.sort(key=lambda pair: pair[0], reverse=True)
    else:
        results.sort(key=lambda pair: pair[1]["name"].lower())

    return [item for _, item in results[:limit]]


def read_local_file_preview(path_str: str, max_chars: int = 8000) -> Optional[str]:
    try:
        p = Path(os.path.expanduser(path_str)).resolve()
        home = Path(os.path.expanduser("~")).resolve()
        if not p.exists() or not p.is_file():
            return None
        if home not in p.parents and p != home:
            return None
        if p.suffix.lower() not in READABLE_EXTS:
            return None
        if p.stat().st_size > 2_000_000:
            return None
        return p.read_text(encoding="utf-8", errors="replace")[:max_chars]
    except Exception:
        return None


def gather_local_file_context(prompt_text: str) -> str:
    home = os.path.expanduser("~")
    sections: List[str] = []

    explicit_paths = re.findall(r"(~(?:/[^\s'\"]+)+|/Users/[^\s'\"]+)", prompt_text or "")
    for ep in explicit_paths[:3]:
        content = read_local_file_preview(ep, max_chars=9000)
        if content is not None:
            sections.append(f"[Isi file lokal: {ep}]\n{content}")

    kw = extract_file_keyword(prompt_text)
    wants_local_help = bool(
        re.search(
            r"\b(file|berkas|dokumen|folder|direktori|baca|bacakan|ringkas|ringkaskan|cek|lihat|cari|carikan|temukan|proyek|project|catatan|kode|script)\b",
            (prompt_text or "").lower(),
        )
    )
    if wants_local_help:
        root_dir = extract_target_dir(prompt_text)
        matches = search_local_files(keyword=kw, root_dir=root_dir, limit=6, recent_only=True)
        if not matches and kw:
            matches = search_local_files(keyword="", root_dir=root_dir, limit=5, recent_only=True)
        if matches:
            summary_lines = [
                f"- {m['name']} | {m['modified_at']} | {m['path']}" for m in matches
            ]
            sections.append(f"[Daftar file lokal relevan di {root_dir}]\n" + "\n".join(summary_lines))
            for m in matches[:2]:
                if len("\n\n".join(sections)) > 12000:
                    break
                preview = read_local_file_preview(m["path"], max_chars=4000)
                if preview:
                    sections.append(f"[Cuplikan isi {m['name']} ({m['path']})]\n{preview}")

    if not sections:
        return f"Direktori home lokal pengguna: {home}."
    return "\n\n".join(sections)[:15000]


def format_file_search_answer(items: List[Dict], root_dir: str, keyword: str = "") -> str:
    if not items:
        if keyword:
            return f'Tidak ditemukan file dengan kata kunci "{keyword}" di {root_dir}.'
        return f"Tidak ditemukan file yang dapat dibaca di {root_dir}."
    scope_label = f' untuk "{keyword}"' if keyword else ""
    header = f"File terbaru di {root_dir}{scope_label}:\n"
    lines = [
        f"{idx}. {item['name']} ({item['modified_at']})\n   {item['path']}"
        for idx, item in enumerate(items, 1)
    ]
    return header + "\n".join(lines)


def ask_gemini_fallback(prompt_text: str, attachments: Optional[List[Dict]] = None) -> str:
    if not GEMINI_API_KEY:
        return "GEMINI_API_KEY kosong."
    model_name = GEMINI_MODEL.removeprefix("models/")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"

    mem_ctx = get_memory_context(8)
    local_ctx = (mem_ctx + "\n\n" if mem_ctx else "") + gather_local_file_context(prompt_text)
    instruction = (
        "Kamu adalah Mia, asisten desktop lokal di macOS milik pengguna. "
        "Server lokal Python sudah membaca file di Mac pengguna dan menyertakan konteks file lokal di bawah ini jika relevan. "
        "Gunakan konteks file lokal tersebut untuk membantu pengguna secara langsung, praktis, dan jelas. "
        "Jika pengguna bertanya dalam bahasa Inggris, jawab dalam bahasa Inggris yang natural; "
        "jika dalam bahasa Indonesia, jawab dalam bahasa Indonesia yang natural."
    )
    user_text = (prompt_text or "").strip() or "Tolong bahas dan ringkas lampiran ini."
    parts: List[Dict] = [
        {"text": f"{instruction}\n\n{local_ctx}\n\nPertanyaan/Pesan pengguna: {user_text}"}
    ]

    for att in (attachments or [])[:4]:
        if not isinstance(att, dict):
            continue
        name = str(att.get("name") or "lampiran")
        mime = str(att.get("mime") or "application/octet-stream")
        b64 = str(att.get("data_base64") or "").strip()
        if not b64:
            continue
        ext = Path(name).suffix.lower()
        if mime.startswith("image/"):
            parts.append({"inline_data": {"mime_type": mime, "data": b64}})
        elif mime.startswith("text/") or ext in READABLE_EXTS:
            try:
                decoded = base64.b64decode(b64).decode("utf-8", errors="replace")[:12000]
                parts.append({"text": f"[Dokumen: {name}]\n{decoded}"})
            except Exception:
                parts.append({"text": f"[Lampiran dokumen: {name} ({mime})]"})
        else:
            parts.append({
                "text": (
                    f"[Lampiran berkas: {name}, tipe: {mime}]. "
                    "Jika isi biner tidak dapat dibaca langsung, jelaskan bahwa berkas terlampir "
                    "dan bantu berdasarkan nama/konteksnya."
                )
            })

    payload = {"contents": [{"role": "user", "parts": parts}]}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_API_KEY},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        candidates = data.get("candidates") or []
        resp_parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text = "".join(p.get("text", "") for p in resp_parts if isinstance(p, dict)).strip()
        return text or "Tidak ada jawaban teks dari model."
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        return f"HTTP {exc.code} dari Gemini API: {detail[:240]}"
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return f"Gagal menghubungi Gemini API: {exc}"


# --- Agent (persona, file, presentasi) ---------------------------------------
try:
    import agents as _agents
except ImportError:  # agents.py belum dipasang: chat tetap jalan tanpa agent
    _agents = None

if _agents is not None:
    try:
        from backend.deck_maker import create_presentation_deck as _deck_tool
    except Exception:  # modul/dependensi presentasi belum ada
        _deck_tool = None
    _agents.register_tools(
        search=lambda keyword, directory, limit, recent: search_local_files(
            keyword=keyword, root_dir=directory, limit=limit, recent_only=recent
        ),
        deck=_deck_tool,
    )


def llm_status() -> dict:
    try:
        import gemini_chat as _gc
        return _gc.provider_status()
    except Exception:  # noqa: BLE001
        return {}


def read_chat_history() -> dict:
    with _HISTORY_LOCK:
        try:
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}


def write_chat_history(data: dict) -> None:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _HISTORY_LOCK:
        # tulis ke file sementara lalu ganti, supaya file tidak rusak jika app mati saat menulis
        fd, tmp = tempfile.mkstemp(dir=str(HISTORY_PATH.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, HISTORY_PATH)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


# Aplikasi yang boleh dibuka Mia. Tambah/hapus di sini: "Nama di folder Applications": (sebutan lain)
ALLOWED_APPS = {
    "Google Chrome": ("chrome",),
    "Safari": (),
    "Spotify": (),
    "Logic Pro": ("logic",),
    "Mail": ("email",),
    "Messages": ("pesan",),
    "Microsoft Excel": ("excel",),
    "Microsoft PowerPoint": ("powerpoint", "ppt"),
    "Freeform": (),
    "Maps": ("peta",),
}


def find_allowed_app(name: str) -> Optional[str]:
    wanted = " ".join(name.lower().split())
    for app, aliases in ALLOWED_APPS.items():
        if wanted == app.lower() or wanted in aliases:
            return app
    return None


class AssistantHandler(SimpleHTTPRequestHandler):
    def _send_json(self, payload: Dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _from_mia_page(self) -> bool:
        origin = self.headers.get("Origin") or ""
        allowed = ("", "http://127.0.0.1:%s" % PORT, "http://localhost:%s" % PORT)
        return origin in allowed and "application/json" in (self.headers.get("Content-Type") or "")

    def _save_backup(self, body) -> None:
        """Simpan cadangan riwayat ke folder Downloads (tanpa menimpa file lama)."""
        if not self._from_mia_page() or not isinstance(body, dict) or not isinstance(body.get("threads"), list):
            self._send_json({"error": "Permintaan ditolak."}, status=403)
            return
        folder = Path.home() / "Downloads"
        stamp = _backup_dt.now().strftime("%Y-%m-%d_%H%M%S")
        target, n = folder / ("mia-backup-%s.json" % stamp), 1
        while target.exists():
            n += 1
            target = folder / ("mia-backup-%s-%d.json" % (stamp, n))
        try:
            folder.mkdir(exist_ok=True)
            target.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError as exc:
            self._send_json({"error": str(exc)}, status=500)
            return
        self._send_json({"ok": True, "path": str(target)})

    def _save_code(self, body) -> None:
        """Simpan blok kode dari chat ke Downloads. File hanya disimpan, tidak dijalankan."""
        if not self._from_mia_page() or not isinstance(body, dict) or not str(body.get("code") or "").strip():
            self._send_json({"error": "Permintaan ditolak."}, status=403)
            return
        exts = {"python": "py", "py": "py", "javascript": "js", "js": "js", "html": "html", "css": "css",
                "json": "json", "bash": "sh", "sh": "sh", "markdown": "md", "md": "md", "csv": "csv"}
        ext = exts.get(str(body.get("lang") or "").lower(), "txt")
        folder = Path.home() / "Downloads"
        stamp = _backup_dt.now().strftime("%Y-%m-%d_%H%M%S")
        target, n = folder / ("mia-script-%s.%s" % (stamp, ext)), 1
        while target.exists():
            n += 1
            target = folder / ("mia-script-%s-%d.%s" % (stamp, n, ext))
        try:
            folder.mkdir(exist_ok=True)
            target.write_text(str(body["code"]) + "\n", encoding="utf-8")
        except OSError as exc:
            self._send_json({"error": str(exc)}, status=500)
            return
        self._send_json({"ok": True, "path": str(target)})

    def _handle_apps(self, path: str, body: Dict) -> None:
        # Hanya terima permintaan dari halaman Mia sendiri, bukan dari situs lain
        if not self._from_mia_page():
            self._send_json({"error": "Permintaan ditolak."}, status=403)
            return
        app = find_allowed_app(str(body.get("name") or ""))
        if path == "/api/apps/find":
            self._send_json({"app": app})
            return
        if app is None:
            self._send_json({"error": "Aplikasi tidak ada di daftar izin."}, status=403)
            return
        result = subprocess.run(["open", "-a", app], capture_output=True, text=True, timeout=15)
        if result.returncode != 0:
            self._send_json({"error": result.stderr.strip() or "Aplikasi tidak ditemukan."}, status=500)
            return
        self._send_json({"ok": True})

    def _stream_chat(self, body: Dict) -> None:
        """Kirim balasan bertahap: satu objek JSON per baris."""
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def emit(obj: Dict) -> None:
            self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
            self.wfile.flush()

        # Bila pengguna menekan Stop, penulisan gagal dan pembacaan dari model ikut berhenti
        set_stream(lambda text: emit({"delta": text}))
        try:
            code, payload = handle_chat_payload(body)
            emit({"done": code, "payload": payload})
        except OSError:
            pass
        finally:
            set_stream(None)

    def _send_bytes(self, data: bytes, content_type: str, extra_headers: Optional[Dict[str, str]] = None) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, file_path: Path, content_type: str) -> None:
        if not file_path.exists() or not file_path.is_file():
            self.send_error(404, "File not found")
            return
        self._send_bytes(file_path.read_bytes(), content_type)

    def _safe_asset_path(self, rel: str) -> Optional[Path]:
        """Resolve path di dalam ASSETS_DIR, tolak path traversal."""
        try:
            rel = unquote(rel).lstrip("/")
            target = (ASSETS_DIR / rel).resolve()
            target.relative_to(ASSETS_DIR.resolve())
            return target
        except (ValueError, OSError):
            return None

    def do_GET(self) -> None:
        clean_path = unquote(self.path.split("?", 1)[0])
        if clean_path in ("/", "/index.html", "/ui", "/ui/index.html"):
            self._send_file(UI_FILE, "text/html; charset=utf-8")
            return

        # === Static assets (FIX: dukung subfolder seperti assets/stickers/*.png) ===
        if clean_path.startswith("/assets/"):
            rel = clean_path.removeprefix("/assets/")
            target_asset = self._safe_asset_path(rel)
            if target_asset is None:
                self.send_error(403, "Forbidden")
                return
            mime = IMAGE_MIME.get(target_asset.suffix.lower(), "application/octet-stream")
            self._send_file(target_asset, mime)
            return

        # === Daftar stiker (FIX: endpoint baru yang dipakai sticker picker) ===
        if clean_path == "/api/stickers":
            sticker_dir = ASSETS_DIR / "stickers"
            stickers: List[Dict] = []
            if sticker_dir.is_dir():
                for f in sorted(sticker_dir.iterdir()):
                    if not f.is_file() or f.name.startswith("."):
                        continue
                    if f.suffix.lower() in IMAGE_EXTS:
                        stickers.append({
                            "name": f.name,
                            "url": "/assets/stickers/" + f.name,
                        })
            self._send_json({"ok": True, "stickers": stickers})
            return

        if clean_path == "/api/spotify":
            self._send_json(get_spotify_state())
            return

        if clean_path == "/api/brief":
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._send_json(get_brief(query.get("lat", [""])[0], query.get("lon", [""])[0]))
            return

        if clean_path == "/api/system":
            self._send_json(get_system_snapshot())
            return

        if clean_path == "/api/voices":
            self._send_json({
                "ok": True,
                "characters": [{k: c[k] for k in ("id", "label", "desc", "voice")} for c in CHARACTER_VOICES],
                "gemini_voices": GEMINI_VOICES,
                "macos_voices": list_macos_voices(),
            })
            return

        if clean_path == "/api/index":
            count = sync_file_index("~", max_files=2500)
            self._send_json({"ok": True, "indexed": count, "db_path": str(DB_PATH)})
            return

        if clean_path == "/api/memory":
            conn = get_db()
            prof = [dict(r) for r in conn.execute("SELECT key, value, updated_at FROM user_profile").fetchall()]
            recent = [dict(r) for r in conn.execute("SELECT role, content, created_at FROM chat_history ORDER BY id DESC LIMIT 10").fetchall()]
            conn.close()
            self._send_json({"ok": True, "profile": prof, "recent_chat": list(reversed(recent)), "db_path": str(DB_PATH)})
            return

        if clean_path == "/api/agents":
            self._send_json({"ok": True, "agents": _agents.list_agents() if _agents else []})
            return

        if clean_path == "/api/history":
            self._send_json(read_chat_history())
            return

        if clean_path == "/health":
            self._send_json({
                "ok": True,
                "home": os.path.expanduser("~"),
                "base_dir": str(BASE_DIR),
                "model": GEMINI_MODEL,
                "gemini_tts_key_set": bool(GEMINI_API_KEY),
                "gemini_tts_model": GEMINI_TTS_MODEL,
                "last_tts_error": LAST_TTS_ERROR,
                "ui_exists": UI_FILE.exists(),
                "llm": llm_status(),
            })
            return

        self.send_error(404, "Not found")

    def do_POST(self) -> None:
        clean_path = unquote(self.path.split("?", 1)[0])
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw_body = self.rfile.read(length) if length > 0 else b"{}"

        try:
            body = json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError:
            self._send_json({"ok": False, "error": "Invalid JSON body"}, status=400)
            return

        if clean_path == "/api/image":
            if not self._from_mia_page() or not isinstance(body, dict):
                self._send_json({"ok": False, "error": "Permintaan ditolak."}, status=403)
                return
            prompt = str(body.get("prompt") or "").strip()
            try:
                width = int(body.get("width") or 768)
                height = int(body.get("height") or 768)
                res = generate_image(prompt=prompt, width=width, height=height)
            except ImageProviderError as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
                return
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "Ukuran width atau height tidak valid."}, status=400)
                return

            if res.get("kind") == "url":
                self._send_json({"ok": True, "url": res["url"]})
                return

            GENERATED_IMAGE_DIR.mkdir(parents=True, exist_ok=True)
            ext = res.get("ext") or "png"
            fname = f"mia_{int(time.time())}_{uuid.uuid4().hex[:8]}.{ext}"
            out_file = GENERATED_IMAGE_DIR / fname
            out_file.write_bytes(res["data"])
            self._send_json({"ok": True, "url": f"/assets/generated/{fname}", "path": str(out_file)})
            return

        if clean_path == "/api/agent/confirm":
            if _agents is None:
                self._send_json({"error": "Agent belum terpasang di server."}, status=501)
                return
            code, payload = _agents.confirm_action(str(body.get("token") or ""), bool(body.get("approve")))
            self._send_json(payload, status=code)
            return

        if clean_path == "/api/history":
            if not isinstance(body, dict) or not isinstance(body.get("threads"), list):
                self._send_json({"ok": False, "error": "Format riwayat tidak valid"}, status=400)
                return
            if len(raw_body) > HISTORY_MAX_BYTES:
                self._send_json({"ok": False, "error": "Riwayat terlalu besar"}, status=413)
                return
            write_chat_history(body)
            self._send_json({"ok": True})
            return

        if clean_path == "/api/spotify":
            if not self._from_mia_page() or not isinstance(body, dict):
                self._send_json({"error": "Permintaan ditolak."}, status=403)
                return
            code, payload = control_spotify(body)
            self._send_json(payload, status=code)
            return

        if clean_path == "/api/volume":
            if not self._from_mia_page() or not isinstance(body, dict):
                self._send_json({"error": "Permintaan ditolak."}, status=403)
                return
            code, payload = set_volume(body)
            self._send_json(payload, status=code)
            return

        if clean_path == "/api/save-code":
            self._save_code(body)
            return

        if clean_path == "/api/backup":
            self._save_backup(body)
            return

        if clean_path in ("/api/apps/find", "/api/apps/open"):
            self._handle_apps(clean_path, body if isinstance(body, dict) else {})
            return

        if clean_path == "/api/chat/stream":
            self._stream_chat(body if isinstance(body, dict) else {})
            return

        if clean_path == "/api/chat":
            code, payload = handle_chat_payload(body if isinstance(body, dict) else {})
            self._send_json(payload, status=code)
            return

        if clean_path == "/api/tts":
            text = str(body.get("text") or "").strip()
            voice_choice = str(body.get("voice") or body.get("mode") or "mia_ceria").strip()
            rate_wpm = int(body.get("rate_wpm") or 185)
            audio_bytes, mime, used_voice = synthesize_speech_bytes(
                text=text, voice_choice=voice_choice, rate_wpm=rate_wpm
            )
            if not audio_bytes:
                self._send_json({"ok": False, "error": "Gagal membuat audio TTS"}, status=500)
                return
            self._send_bytes(
                audio_bytes,
                mime,
                extra_headers={"X-Voice-Used": used_voice},
            )
            return

        if clean_path == "/api/search":
            keyword = str(body.get("query") or body.get("keyword") or "").strip()
            root_dir = os.path.expanduser(str(body.get("directory") or "~").strip() or "~")
            limit = int(body.get("limit") or 12)
            items = search_local_files(
                keyword=keyword,
                root_dir=root_dir,
                limit=max(1, min(limit, 30)),
                recent_only=True,
            )
            self._send_json(
                {
                    "ok": True,
                    "action": "search_files",
                    "directory": root_dir,
                    "keyword": keyword,
                    "files": items,
                    "answer": format_file_search_answer(items, root_dir, keyword),
                }
            )
            return

        if clean_path == "/api/command":
            prompt = str(body.get("prompt") or "").strip()
            if prompt:
                remember_user_facts(prompt)
                save_chat_turn("user", prompt)
            attachments = body.get("attachments") if isinstance(body.get("attachments"), list) else []
            if not prompt and not attachments:
                self._send_json({"ok": False, "error": "Prompt kosong"}, status=400)
                return

            if not attachments and is_recent_file_prompt(prompt):
                root_dir = extract_target_dir(prompt)
                keyword = extract_file_keyword(prompt)
                items = search_local_files(
                    keyword=keyword,
                    root_dir=root_dir,
                    limit=12,
                    recent_only=True,
                )
                sys_snap = get_system_snapshot()
                ans = format_file_search_answer(items, root_dir, keyword)
                save_chat_turn("assistant", ans)
                self._send_json(
                    {
                        "ok": True,
                        "action": "answer_question",
                        "directory": root_dir,
                        "system": sys_snap,
                        "files": items,
                        "answer": ans,
                    }
                )
                return

            answer = ask_gemini_fallback(prompt, attachments=attachments)
            save_chat_turn("assistant", answer)
            self._send_json({"ok": True, "action": "answer_question", "answer": answer})
            return

        self._send_json({"ok": False, "error": f"Unknown endpoint: {clean_path}"}, status=404)

    def log_message(self, fmt: str, *args) -> None:
        print(f"[{self.log_date_time_string()}] " + (fmt % args))


def main() -> None:
    os.chdir(BASE_DIR)
    server = ThreadingHTTPServer((HOST, PORT), AssistantHandler)
    print(f"Server berjalan di http://{HOST}:{PORT} (model: {GEMINI_MODEL}, ui_exists: {UI_FILE.exists()})")
    _st = llm_status()
    print(f"Model chat: gemini={'ya' if _st.get('gemini') else 'tidak'}, cloudflare={'ya' if _st.get('cloudflare') else 'tidak'}, huggingface={'ya' if _st.get('huggingface') else 'tidak'}, mode={_st.get('mode', 'auto')}")
    if not GEMINI_API_KEY:
        print("[PERINGATAN] GEMINI_API_KEY belum diatur: suara Gemini tidak akan jalan"
              + ("" if (_st.get("cloudflare") or _st.get("huggingface")) else " dan chat juga tidak akan jalan (belum ada Cloudflare/Hugging Face)")
              + ". Isi file .env (lihat env.example) lalu jalankan ulang server.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
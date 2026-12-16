import base64
import io
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
import wave
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import time
import urllib.parse
import xml.etree.ElementTree as ET

from gemini_chat import handle_chat_payload
import agents
import persona

BASE_DIR = Path(__file__).resolve().parent
UI_DIR = BASE_DIR / "ui"
ASSETS_DIR = BASE_DIR / "assets"
STICKERS_DIR = UI_DIR / "assets" / "stickers"
STICKERS_DIR.mkdir(parents=True, exist_ok=True) 
STICKER_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}

TELEMETRY_PATHS = {"/api/status", "/api/system", "/status", "/system"}
GEMINI_VOICE_MAP = {
    "Mia Ceria": "Leda",
    "Kakak Lembut": "Aoede",
    "Profesional": "Kore",
    "Mas Santai": "Puck",
    "Pak Dosen": "Charon",
    "Narator Malam": "Fenrir",
    "Si Semangat": "Zephyr",
}


def _load_gemini_api_key() -> str:
    key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if key:
        return key
    env_file = BASE_DIR / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            clean = line.strip()
            if not clean or clean.startswith("#") or "=" not in clean:
                continue
            k, v = clean.split("=", 1)
            if k.strip() in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
                val = v.strip().strip('"').strip("'")
                if val:
                    return val
    return ""


def _read_cpu_percent() -> float:
    try:
        out = subprocess.check_output(["ps", "-A", "-o", "%cpu"], text=True, timeout=3)
        total = sum(float(x.strip()) for x in out.splitlines()[1:] if x.strip())
        return round(min(100.0, total / (os.cpu_count() or 1)), 1)
    except Exception:
        return 0.0


def _read_memory_info() -> dict:
    total_bytes = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    used_bytes = 0
    try:
        vm = subprocess.check_output(["vm_stat"], text=True, timeout=3)
        psize = 4096
        for line in vm.splitlines():
            if "page size of" in line:
                nums = [int(p) for p in line.split() if p.isdigit()]
                if nums:
                    psize = nums[0]
            elif any(k in line for k in ("Pages active", "Pages wired down", "Pages occupied by compressor")):
                nums = [int(t.rstrip(".")) for t in line.split() if t.rstrip(".").isdigit()]
                if nums:
                    used_bytes += nums[0] * psize
    except Exception:
        used_bytes = 0
    return {
        "total_gb": round(total_bytes / (1024**3), 2),
        "used_gb": round(used_bytes / (1024**3), 2),
        "percent": round((used_bytes / total_bytes) * 100, 1) if total_bytes else 0.0,
    }


def _read_disk_info() -> dict:
    du = shutil.disk_usage(str(BASE_DIR))
    used = du.total - du.free
    return {
        "total_gb": round(du.total / (1024**3), 2),
        "free_gb": round(du.free / (1024**3), 2),
        "percent": round((used / du.total) * 100, 1) if du.total else 0.0,
    }


def build_telemetry() -> dict:
    return {
        "ok": True,
        "cpu_percent": _read_cpu_percent(),
        "memory": _read_memory_info(),
        "disk": _read_disk_info(),
    }


def _list_custom_stickers() -> list[dict]:
    items = []
    if not STICKERS_DIR.is_dir():
        return items
    for p in sorted(STICKERS_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() in STICKER_EXTS:
            items.append({
                "id": p.stem,
                "filename": p.name,
                "url": f"/assets/stickers/{p.name}",
            })
    return items


# ---------- Ringkasan pagi: cuaca (Open-Meteo) + tren Google Indonesia ----------
_WEATHER_CODES = {
    0: "Cerah", 1: "Cerah berawan", 2: "Berawan sebagian", 3: "Mendung",
    45: "Berkabut", 48: "Berkabut", 51: "Gerimis ringan", 53: "Gerimis", 55: "Gerimis lebat",
    61: "Hujan ringan", 63: "Hujan", 65: "Hujan lebat", 80: "Hujan lokal ringan", 81: "Hujan lokal", 82: "Hujan lokal lebat",
    95: "Badai petir", 96: "Badai petir dan es", 99: "Badai petir dan es",
}
_brief_cache: dict = {}


def _http_json(url: str, timeout: int = 8) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "MiaAssistant/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _locate(lat, lon):
    """Kembalikan (lat, lon, nama_tempat, perkiraan). Tanpa koordinat dari browser, pakai perkiraan dari IP."""
    if lat is not None and lon is not None:
        place = "lokasimu"
        try:
            g = _http_json(f"https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=10&lat={lat}&lon={lon}&accept-language=id")
            a = g.get("address") or {}
            place = a.get("city") or a.get("town") or a.get("county") or a.get("state") or place
        except Exception:
            pass
        return lat, lon, place, False
    try:
        g = _http_json("https://ipwho.is/")
        if g.get("success"):
            return float(g["latitude"]), float(g["longitude"]), g.get("city") or g.get("region") or "lokasimu", True
    except Exception:
        pass
    return None


def _fetch_weather(lat: float, lon: float) -> dict:
    q = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 1,
        "current": "temperature_2m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
    })
    d = _http_json("https://api.open-meteo.com/v1/forecast?" + q)
    cur, day = d["current"], d["daily"]
    return {
        "condition": _WEATHER_CODES.get(int(cur.get("weather_code", 0)), "Cuaca tidak diketahui"),
        "temp": cur["temperature_2m"],
        "min": day["temperature_2m_min"][0],
        "max": day["temperature_2m_max"][0],
        "rain": int(day["precipitation_probability_max"][0] or 0),
    }


def _fetch_trends(limit: int = 5) -> list:
    req = urllib.request.Request("https://trends.google.com/trending/rss?geo=ID", headers={"User-Agent": "MiaAssistant/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        root = ET.fromstring(resp.read())
    return [(it.findtext("title") or "").strip() for it in root.iter("item") if (it.findtext("title") or "").strip()][:limit]


def build_brief(lat, lon) -> dict:
    key = (round(lat, 2), round(lon, 2)) if lat is not None and lon is not None else None
    hit = _brief_cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    out = {"ok": True, "place": "", "approximate": False, "weather": None, "trends": []}
    loc = _locate(lat, lon)
    if loc:
        la, lo, out["place"], out["approximate"] = loc
        try:
            out["weather"] = _fetch_weather(la, lo)
        except Exception:
            pass
    try:
        out["trends"] = _fetch_trends()
    except Exception:
        pass
    if out["weather"] or out["trends"]:
        _brief_cache[key] = (time.time(), out)
    return out


class MiaHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(UI_DIR), **kwargs)

    def _send_json(self, status_code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, target: Path) -> None:
        self.extensions_map.update({
            ".glb": "model/gltf-binary",
            ".gltf": "model/gltf+json",
            ".webp": "image/webp",
        })
        ext = target.suffix.lower()
        ctype = "image/webp" if ext == ".webp" else (self.guess_type(str(target)) or "application/octet-stream")
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in TELEMETRY_PATHS:
            self._send_json(200, build_telemetry())
            return
        if path == "/api/brief":
            qs = urllib.parse.parse_qs(self.path.partition("?")[2])
            try:
                lat, lon = float(qs["lat"][0]), float(qs["lon"][0])
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise ValueError
            except (KeyError, ValueError, IndexError):
                lat = lon = None
            self._send_json(200, build_brief(lat, lon))
            return
        if path == "/api/persona":
            self._send_json(200, {"ok": True, "bond": persona.public_state()})
            return
        if path == "/api/agents":
            self._send_json(200, {"ok": True, "default": "mia", "agents": agents.list_agents()})
            return
        if path == "/api/stickers":
            self._send_json(200, {"ok": True, "stickers": _list_custom_stickers()})
            return
        if path.startswith("/assets/stickers/") or path.startswith("/stickers/"):
            prefix = "/assets/stickers/" if path.startswith("/assets/stickers/") else "/stickers/"
            rel = path[len(prefix):]
            safe_name = Path(rel).name
            if safe_name != rel or not safe_name:
                self._send_json(400, {"error": "Nama file stiker tidak valid."})
                return
            root = STICKERS_DIR.resolve()
            target = (root / safe_name).resolve()
            if (root in target.parents) and target.is_file() and target.suffix.lower() in STICKER_EXTS:
                self._send_file(target)
                return
            self._send_json(404, {"error": "Stiker tidak ditemukan."})
            return
        if path == "/assets" or path.startswith("/assets/"):
            rel = path[8:] if path.startswith("/assets/") else ""
            root = ASSETS_DIR.resolve()
            target = (root / rel).resolve()
            if (root in target.parents or target == root) and target.is_file():
                self._send_file(target)
                return
            self._send_json(404, {"error": "Aset tidak ditemukan."})
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw_body.decode("utf-8"))
            if not isinstance(body, dict):
                body = {}
        except Exception:
            body = {}

        if path == "/api/tts":
            text = str(body.get("text") or "").strip()[:1200]
            voice_key = str(body.get("voice") or "").strip()
            if not text:
                self._send_json(400, {"error": "Teks kosong."})
                return
            api_key = _load_gemini_api_key()
            if not api_key:
                self._send_json(500, {"error": "GEMINI_API_KEY belum diatur."})
                return
            gvoice = GEMINI_VOICE_MAP.get(voice_key, "Leda")
            model_name = os.environ.get("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts").strip()
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
            req_body = {
                "contents": [{"parts": [{"text": f"Bacakan dengan ekspresi {voice_key or 'ramah'}: {text}"}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": gvoice}}},
                },
            }
            try:
                req = urllib.request.Request(
                    url,
                    data=json.dumps(req_body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    res_json = json.loads(resp.read().decode("utf-8"))
                parts = (((res_json.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                inline = next((pt.get("inlineData") for pt in parts if pt.get("inlineData")), None)
                if not inline or not inline.get("data"):
                    self._send_json(502, {"error": "Respons audio Gemini kosong."})
                    return
                mime = str(inline.get("mimeType") or "audio/pcm").lower()
                raw_audio = base64.b64decode(inline["data"])
                if "wav" in mime:
                    out_bytes, out_mime = raw_audio, "audio/wav"
                elif "mp3" in mime or "mpeg" in mime:
                    out_bytes, out_mime = raw_audio, "audio/mpeg"
                elif "ogg" in mime:
                    out_bytes, out_mime = raw_audio, "audio/ogg"
                else:
                    buf = io.BytesIO()
                    with wave.open(buf, "wb") as wf:
                        wf.setnchannels(1)
                        wf.setsampwidth(2)
                        wf.setframerate(24000)
                        wf.writeframes(raw_audio)
                    out_bytes, out_mime = buf.getvalue(), "audio/wav"
                data_url = f"data:{out_mime};base64,{base64.b64encode(out_bytes).decode('ascii')}"
                self._send_json(200, {"audioDataUrl": data_url, "url": data_url})
                return
            except urllib.error.HTTPError as exc:
                self._send_json(exc.code, {"error": f"Gemini TTS error: {exc.read().decode('utf-8', errors='ignore')[:300]}"})
                return
            except Exception as exc:
                self._send_json(500, {"error": f"Gagal memanggil Gemini TTS: {exc}"})
                return

        if path == "/api/persona":
            bond = persona.reset() if body.get("reset") else persona.set_user_name(str(body.get("user_name") or ""))
            self._send_json(200, {"ok": True, "bond": bond})
            return

        if path in ("/api/confirm", "/api/agent/confirm"):
            code, result = agents.confirm_action(str(body.get("token") or ""), bool(body.get("approve")))
            self._send_json(code, result)
            return

        if path == "/api/stickers/upload":
            raw_id = str(body.get("sticker_id") or Path(str(body.get("filename") or "")).stem).strip().lower()
            clean_id = "".join(ch for ch in raw_id if ch.isalnum() or ch == "_")
            orig_ext = Path(str(body.get("filename") or "")).suffix.lower()
            data_url = str(body.get("data_url") or "")
            if not clean_id:
                self._send_json(400, {"error": "ID stiker tidak valid."})
                return
            ext = orig_ext if orig_ext in STICKER_EXTS else ".webp"
            if ";base64," in data_url:
                header_part, b64_part = data_url.split(";base64,", 1)
                if "png" in header_part:
                    ext = ".png"
                elif "jpeg" in header_part or "jpg" in header_part:
                    ext = ".jpg"
                elif "webp" in header_part:
                    ext = ".webp"
                elif "gif" in header_part:
                    ext = ".gif"
                raw_img = base64.b64decode(b64_part)
            elif body.get("base64"):
                raw_img = base64.b64decode(str(body["base64"]))
            else:
                self._send_json(400, {"error": "Data gambar tidak ditemukan."})
                return
            dest = STICKERS_DIR / f"{clean_id}{ext}"
            dest.write_bytes(raw_img)
            self._send_json(200, {
                "ok": True,
                "sticker": {"id": clean_id, "filename": dest.name, "url": f"/assets/stickers/{dest.name}"},
                "stickers": _list_custom_stickers(),
            })
            return

        if path != "/api/chat":
            self._send_json(404, {"error": "Endpoint tidak ditemukan."})
            return

        code, result = handle_chat_payload(body)
        agents.limit_stickers(str(body.get("prompt") or body.get("message") or ""), result)
        self._send_json(code, result)

    def log_message(self, format: str, *args) -> None:
        msg = format % args
        if " 404 " in msg:
            return
        print("[server_mia]", msg)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8765), MiaHandler)
    print("Server Mia aktif di http://127.0.0.1:8765")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
    finally:
        server.server_close()
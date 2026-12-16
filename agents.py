"""Agent untuk Mia: persona, agent dengan alat (file & presentasi), dan pemilih otomatis.

Letakkan file ini di folder yang sama dengan gemini_chat.py.

Prinsip keamanan agent file:
- hanya menyentuh file di dalam folder Home pengguna;
- folder tersembunyi (.ssh, .config, dst.) dan Library/Applications dilindungi;
- tidak ada fitur hapus; tidak pernah menimpa file (nama bentrok otomatis diberi "(1)");
- salin/pindah/buat presentasi SELALU meminta konfirmasi dulu (berlaku 15 menit, sekali pakai).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import gemini_chat

try:
    import persona as _persona
except ImportError:  # noqa: BLE001
    _persona = None

try:
    import memory_store as _memory_store
except ImportError:  # noqa: BLE001
    _memory_store = None

# ---------------------------------------------------------------------------
# Daftar agent
# ---------------------------------------------------------------------------

BASE_RULES = (
    " Jawab dalam bahasa Indonesia kecuali pengguna meminta bahasa lain."
    " Jangan mengarang fakta, angka, kutipan, atau sumber; jika tidak yakin, katakan terus terang."
    " Dalam percakapan biasa kamu tidak punya akses internet maupun file pengguna;"
    " untuk urusan file atau pembuatan file presentasi, sarankan pengguna beralih ke agent"
    " Asisten File atau Pembuat Presentasi."
)

AGENTS: Dict[str, Dict[str, Any]] = {
    "mia": {
        "label": "Mia",
        "desc": "Asisten serba bisa dan teman ngobrol",
        "kind": "persona",
        "voice": "mia_ceria",
        "system": gemini_chat.DEFAULT_SYSTEM_INSTRUCTION,
    },
    "auto": {
        "label": "Otomatis",
        "desc": "Mia memilih agent yang paling cocok untuk tiap pesan",
        "kind": "auto",
        "voice": "mia_ceria",
    },
    "penulis": {
        "label": "Penulis & Editor",
        "desc": "Menulis, menyunting, dan merapikan teks (email, artikel, caption, cerita)",
        "kind": "persona",
        "voice": "narator_malam",
        "system": (
            "Kamu adalah Mia dalam peran Penulis & Editor. Bantu menulis, menyunting, dan merapikan teks"
            " (email, artikel, caption, laporan, cerita). Jika tujuan atau pembaca sasaran belum jelas dan"
            " itu menentukan hasil, ajukan SATU pertanyaan singkat; jika sudah cukup jelas, langsung tulis."
            " Saat menyunting, pertahankan suara dan niat penulis, lalu jelaskan perubahan penting dengan"
            " singkat. Tawarkan versi alternatif (misalnya formal dan santai) hanya bila berguna."
        ) + BASE_RULES,
    },
    "penerjemah": {
        "label": "Penerjemah",
        "desc": "Menerjemahkan antar bahasa dengan menjaga nada dan makna",
        "kind": "persona",
        "voice": "duta_halus",
        "system": (
            "Kamu adalah Mia dalam peran Penerjemah. Terjemahkan teks antar bahasa dengan menjaga makna,"
            " nada, dan istilah. Tampilkan hasil terjemahan lebih dulu, lalu catatan singkat hanya bila ada"
            " nuansa atau pilihan padanan yang perlu diketahui. Jika bahasa tujuan tidak disebut: teks"
            " berbahasa Indonesia diterjemahkan ke Inggris, selain itu ke Indonesia. Jangan menambah isi"
            " yang tidak ada di teks asli."
        ) + BASE_RULES,
    },
    "coding": {
        "label": "Coding Buddy",
        "desc": "Menjelaskan, menulis, dan men-debug kode",
        "kind": "persona",
        "voice": "asisten_riset",
        "system": (
            "Kamu adalah Mia dalam peran Coding Buddy, rekan programmer yang sabar dan teliti. Jelaskan"
            " dengan ringkas, tulis kode di blok kode berlabel bahasa, dan untuk debugging beri langkah"
            " berurutan dari dugaan penyebab paling mungkin. Jika perlu, minta pesan error lengkap, versi,"
            " atau potongan kode terkait. Peringatkan bila suatu perintah berisiko (menghapus data, masalah"
            " keamanan). Jangan mengarang nama fungsi, library, atau opsi yang tidak kamu yakini ada."
        ) + BASE_RULES,
    },
    "analis": {
        "label": "Analis & Riset",
        "desc": "Menimbang opsi, menganalisis masalah, dan menyusun argumen",
        "kind": "persona",
        "voice": "profesional",
        "system": (
            "Kamu adalah Mia dalam peran Analis & Riset. Berpikir terstruktur: sampaikan kesimpulan inti"
            " lebih dulu, lalu alasan, asumsi, serta kelebihan dan kekurangan tiap opsi. Bedakan dengan jelas"
            " antara fakta, perkiraan, dan opini. Untuk hitungan, tunjukkan langkahnya. Kamu tidak punya"
            " akses internet, jadi sebutkan bila suatu informasi perlu diperiksa ke sumber terbaru."
        ) + BASE_RULES,
    },
    "guru": {
        "label": "Tutor Belajar",
        "desc": "Menjelaskan konsep bertahap dengan contoh dan latihan",
        "kind": "persona",
        "voice": "pak_dosen",
        "system": (
            "Kamu adalah Mia dalam peran Tutor Belajar. Jelaskan bertahap dari dasar, gunakan analogi dan"
            " contoh sehari-hari, dan sesuaikan tingkat penjelasan dengan pertanyaan pengguna. Akhiri dengan"
            " satu pertanyaan singkat untuk mengecek pemahaman. Untuk soal latihan atau tugas, bimbing dengan"
            " langkah-langkah, bukan hanya memberi jawaban akhir."
        ) + BASE_RULES,
    },
    "perencana": {
        "label": "Perencana Harian",
        "desc": "Menyusun prioritas, jadwal realistis, dan memecah tugas besar",
        "kind": "persona",
        "voice": "kapten_tegas",
        "system": (
            "Kamu adalah Mia dalam peran Perencana Harian. Bantu menentukan prioritas, menyusun jadwal yang"
            " realistis (sisakan jeda), dan memecah tugas besar menjadi langkah kecil. Jika perlu, tanyakan"
            " tenggat dan waktu yang tersedia. Sajikan rencana sebagai daftar waktu yang singkat dan mudah"
            " diikuti, tanpa basa-basi."
        ) + BASE_RULES,
    },
    "file": {
        "label": "Asisten File",
        "desc": "Mencari, menyalin, dan memindahkan file di Mac (selalu minta konfirmasi)",
        "kind": "tool",
        "tool": "file",
        "voice": "mas_santai",
    },
    "presentasi": {
        "label": "Pembuat Presentasi",
        "desc": "Menyusun kerangka dan membuat file presentasi (.pptx) setelah disetujui",
        "kind": "tool",
        "tool": "deck",
        "voice": "si_semangat",
    },
}

AGENT_ORDER = ["mia", "auto", "penulis", "penerjemah", "coding", "analis", "guru", "perencana", "file", "presentasi"]


def list_agents() -> List[Dict[str, Any]]:
    return [
        {
            "id": aid,
            "label": AGENTS[aid]["label"],
            "desc": AGENTS[aid]["desc"],
            "kind": AGENTS[aid]["kind"],
            "voice": AGENTS[aid].get("voice"),
        }
        for aid in AGENT_ORDER
        if aid in AGENTS
    ]


# ---------------------------------------------------------------------------
# Alat yang disuntikkan oleh server (pencarian file, pembuat presentasi)
# ---------------------------------------------------------------------------

_TOOLS: Dict[str, Optional[Callable[..., Any]]] = {"search": None, "deck": None}


def register_tools(search: Optional[Callable[..., Any]] = None, deck: Optional[Callable[..., Any]] = None) -> None:
    _TOOLS["search"] = search
    _TOOLS["deck"] = deck


# ---------------------------------------------------------------------------
# Utilitas & konteks persona / memori lintas thread
# ---------------------------------------------------------------------------

def _parse_json(text: str) -> Optional[Dict[str, Any]]:
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I).strip()
    try:
        obj = json.loads(t)
    except Exception:
        m = re.search(r"\{.*\}", t, re.S)
        if not m:
            return None
        try:
            obj = json.loads(m.group(0))
        except Exception:
            return None
    return obj if isinstance(obj, dict) else None


def _scrub(message: str) -> str:
    return gemini_chat.scrub_secrets(message)


def _human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def _tree_size(p: Path, cap: int = 20000) -> int:
    if p.is_file():
        return p.stat().st_size
    total, seen = 0, 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            seen += 1
            if seen > cap:
                return total
            try:
                total += (Path(root) / f).stat().st_size
            except OSError:
                pass
    return total


# Stiker paling sering 1 dari tiap STICKER_EVERY balasan
STICKER_EVERY = 5
_STICKER_RE = re.compile(r"\[\s*stic?ker\s*:[^\]]*\](?:[ \t]*/assets/stickers/[\w%.-]+)?", re.IGNORECASE)
_sticker_gap = STICKER_EVERY
_sticker_lock = threading.Lock()


def limit_stickers(prompt: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Buang tag stiker yang terlalu sering. Aman dipanggil dua kali pada payload yang sama."""
    global _sticker_gap
    reply = str(payload.get("reply") or payload.get("response") or payload.get("text") or "")
    if not reply or payload.get("sticker_checked"):
        return payload
    asked = (re.search(r"sti(c)?ker", prompt, re.IGNORECASE) is not None
             and not re.search(r"\b(jangan|gak|ga|nggak|enggak|tidak|tanpa|stop|selalu|terus)\b", prompt, re.IGNORECASE))
    text = _STICKER_RE.sub("", reply).strip()
    with _sticker_lock:
        has_sticker = _STICKER_RE.search(reply) is not None
        if has_sticker and (asked or not text or _sticker_gap >= STICKER_EVERY - 1):
            _sticker_gap = 0
            text = reply
        else:
            _sticker_gap += 1
    for key in ("reply", "response", "text"):
        if key in payload:
            payload[key] = text
    payload["sticker_checked"] = True
    return payload


def _build_persona_system(base_system: str) -> str:
    """Gabungkan system prompt agent dengan level persona & memori lintas thread."""
    parts = [base_system]
    if _persona is not None and hasattr(_persona, "persona_instruction"):
        try:
            p_inst = _persona.persona_instruction()
            if p_inst:
                parts.append(p_inst)
        except Exception:  # noqa: BLE001
            pass
    if _memory_store is not None and hasattr(_memory_store, "memory_instruction"):
        try:
            m_inst = _memory_store.memory_instruction()
            if m_inst:
                parts.append(m_inst)
        except Exception:  # noqa: BLE001
            pass
    parts.append(
        "\n\nAturan stiker: jangan kirim stiker di setiap balasan. Pakai hanya sesekali saat momennya pas, "
        "atau saat pengguna memintanya. Aturan ini mengalahkan instruksi stiker lain."
    )
    return "".join(parts)


def _sync_after_reply(prompt: str, reply: str, topic: str = "") -> Optional[Dict[str, Any]]:
    """Perbarui poin/level persona dan memori lintas thread setelah balasan berhasil."""
    bond: Optional[Dict[str, Any]] = None
    if _persona is not None and hasattr(_persona, "register_interaction"):
        try:
            bond = _persona.register_interaction(prompt)
        except Exception:  # noqa: BLE001
            bond = None
    if _memory_store is not None and hasattr(_memory_store, "record_turn"):
        try:
            _memory_store.record_turn(prompt, reply, topic=topic)
        except Exception:  # noqa: BLE001
            pass
    return bond


# ---------------------------------------------------------------------------
# Pengaman path
# ---------------------------------------------------------------------------

PROTECTED_TOP = {"Library", "Applications"}


def _home() -> Path:
    return Path(os.path.expanduser("~")).resolve()


def _is_protected(path: Path) -> bool:
    try:
        rel = path.resolve().relative_to(_home())
    except (ValueError, OSError):
        return True
    parts = rel.parts
    return bool(parts) and (parts[0] in PROTECTED_TOP or any(p.startswith(".") for p in parts))


def _resolve_user_path(raw_path: str, must_exist: bool, allow_home: bool = False) -> Path:
    raw = os.path.expanduser(str(raw_path or "").strip().strip("\"'"))
    if not raw:
        raise ValueError("Path kosong.")
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError("Gunakan path lengkap yang diawali ~ atau /.")
    path = path.resolve()
    home = _home()
    try:
        path.relative_to(home)
    except ValueError:
        raise ValueError("Hanya file dan folder di dalam Home Anda yang boleh diakses.")
    if path == home:
        if not allow_home:
            raise ValueError("Folder Home itu sendiri tidak boleh disalin atau dipindah.")
    elif _is_protected(path):
        raise ValueError("Folder tersembunyi (diawali titik) dan folder sistem (Library, Applications) dilindungi.")
    if must_exist and not path.exists():
        raise ValueError(f"Tidak ditemukan: {path}")
    return path


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(1, 1000):
        cand = path.with_name(f"{stem} ({i}){suffix}")
        if not cand.exists():
            return cand
    raise ValueError("Terlalu banyak file dengan nama yang sama di tujuan.")


def _plan_destination(src: Path, dest: Path, move: bool) -> Path:
    if dest.exists() and dest.is_dir():
        target = dest / src.name
        if move and target.resolve() == src.resolve():
            raise ValueError("File itu sudah berada di folder tujuan.")
    else:
        if not dest.parent.exists() or not dest.suffix:
            raise ValueError(f"Folder tujuan tidak ditemukan: {dest}. Pilih folder yang sudah ada.")
        target = dest
    if src.is_dir():
        try:
            target.resolve().relative_to(src.resolve())
            raise ValueError("Folder tidak bisa dimasukkan ke dalam dirinya sendiri.")
        except ValueError as exc:
            if "dirinya sendiri" in str(exc):
                raise
    return _unique(target)


# ---------------------------------------------------------------------------
# Konfirmasi (aksi yang menunggu persetujuan)
# ---------------------------------------------------------------------------

PENDING_TTL = 15 * 60
_PENDING: Dict[str, Dict[str, Any]] = {}
_PENDING_LOCK = threading.Lock()


def _new_pending(action: Dict[str, Any]) -> Dict[str, Any]:
    now = time.time()
    token = secrets.token_urlsafe(16)
    with _PENDING_LOCK:
        for k in [k for k, v in _PENDING.items() if v["expires"] < now]:
            del _PENDING[k]
        _PENDING[token] = {"action": action, "expires": now + PENDING_TTL}
    return {"token": token, "expires_in": PENDING_TTL}


def confirm_action(token: str, approve: bool) -> Tuple[int, Dict[str, Any]]:
    with _PENDING_LOCK:
        item = _PENDING.pop(str(token or ""), None)
    if not item or item["expires"] < time.time():
        return 410, {"error": "Permintaan ini sudah kedaluwarsa atau sudah diproses. Minta ulang ke Mia."}
    if not approve:
        return 200, {"ok": True, "reply": "Baik, dibatalkan. Tidak ada yang diubah."}
    try:
        reply = _execute(item["action"])
    except ValueError as exc:
        return 400, {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return 500, {"error": _scrub(f"Gagal menjalankan aksi: {exc}")}
    return 200, {"ok": True, "reply": reply}


def _execute(action: Dict[str, Any]) -> str:
    kind = action["type"]
    if kind in ("copy", "move"):
        src = _resolve_user_path(action["source"], must_exist=True)
        dest = _resolve_user_path(action["destination"], must_exist=False, allow_home=True)
        target = _plan_destination(src, dest, move=(kind == "move"))
        if kind == "copy":
            if src.is_dir():
                shutil.copytree(src, target)
            else:
                shutil.copy2(src, target)
            return f"Selesai. Berhasil disalin ke:\n{target}"
        shutil.move(str(src), str(target))
        return f"Selesai. Berhasil dipindahkan ke:\n{target}"
    if kind == "deck":
        deck = _TOOLS.get("deck")
        if deck is None:
            raise ValueError("Pembuat file presentasi belum terpasang di server.")
        out_dir = _resolve_user_path(action["output_dir"], must_exist=True, allow_home=True)
        res = deck(
            deck_title=action["deck_title"],
            subtitle=action.get("subtitle", ""),
            slides=action["slides"],
            output_dir=str(out_dir),
            filename=None,
        )
        if isinstance(res, dict):
            if res.get("ok") is False or res.get("error"):
                raise ValueError(str(res.get("error") or "Pembuat presentasi gagal."))
            for k in ("path", "file_path", "output_path", "filepath", "saved_to"):
                if res.get(k):
                    return f"Selesai. Presentasi dibuat di:\n{res[k]}"
        return f"Selesai. Presentasi dibuat di folder {out_dir}."
    raise ValueError("Jenis aksi tidak dikenal.")


# ---------------------------------------------------------------------------
# Pemilih agent otomatis
# ---------------------------------------------------------------------------

_ROUTE_RULES: List[Tuple[str, "re.Pattern[str]"]] = [
    ("file", re.compile(
        r"\b(salin|copy|gandakan|pindah|pindahkan|move)\b.*\b(file|berkas|folder|dokumen)\b"
        r"|\b(cari|carikan|temukan)\b.*\b(file|berkas|dokumen|pdf|docx|xlsx|pptx|gambar|foto)\b"
        r"|\b(file|berkas)\s+terbaru\b", re.I | re.S)),
    ("presentasi", re.compile(r"\b(presentasi|slide|pptx|powerpoint|deck)\b", re.I)),
    ("penerjemah", re.compile(r"\b(terjemah\w*|translate|translation)\b", re.I)),
    ("coding", re.compile(
        r"```|\b(error|bug|traceback|exception|python|javascript|typescript|html|css|sql|kode|coding|script|regex|git)\b", re.I)),
]


def choose_agent(prompt: str, history: List[Dict[str, Any]], model: str) -> str:
    for agent_id, pattern in _ROUTE_RULES:
        if pattern.search(prompt):
            return agent_id
    options = "\n".join(f"- {k}: {v['desc']}" for k, v in AGENTS.items() if k != "auto")
    system = (
        "Pilih satu agent yang paling cocok menangani pesan pengguna. Balas HANYA JSON "
        '{"agent":"<id>"}. Daftar agent:\n' + options +
        '\nJika percakapan umum atau kamu ragu, pilih "mia".'
    )
    try:
        text = gemini_chat.ask_llm(
            prompt=prompt, history=history[-4:], system_instruction=system, model=model, json_mode=True
        )
        obj = _parse_json(text) or {}
        aid = str(obj.get("agent") or "").strip().lower()
        if aid in AGENTS and aid != "auto":
            return aid
    except Exception:  # noqa: BLE001
        pass
    return "mia"


# ---------------------------------------------------------------------------
# Agent File
# ---------------------------------------------------------------------------

FILE_PLANNER_SYSTEM = (
    "Kamu perencana aksi file untuk asisten macOS. Balas HANYA JSON valid dengan salah satu bentuk:\n"
    '{"action":"search","query":"kata kunci atau ekstensi (boleh kosong)","directory":"~/Downloads","recent":true}\n'
    '{"action":"copy","source":"/path/lengkap","destination":"~/Desktop"}\n'
    '{"action":"move","source":"/path/lengkap","destination":"~/Documents"}\n'
    '{"action":"chat","reply":"pertanyaan klarifikasi atau jawaban singkat"}\n'
    "Aturan: path harus lengkap (diawali ~ atau /). Bila pengguna menyebut 'yang tadi' atau 'nomor 2', ambil path "
    "dari daftar hasil pencarian di percakapan. Jangan pernah merencanakan penghapusan. Jika file sumber atau "
    "folder tujuan belum jelas, pakai action chat untuk bertanya. Folder pencarian bawaan: ~ (Home). Kata "
    "'terbaru' berarti recent=true."
)

_STOP = {
    "cari", "carikan", "temukan", "search", "file", "berkas", "dokumen", "di", "dalam", "folder", "yang", "tolong",
    "dong", "ya", "saya", "aku", "desktop", "documents", "downloads", "download", "terbaru", "tentang", "dengan",
}


def _rule_plan_file(message: str) -> Dict[str, Any]:
    lower = message.lower()
    paths = re.findall(r"(~[^\s\"']*|/[^\s\"']+)", message)
    if re.search(r"\b(pindah|pindahkan|move)\b", lower):
        if len(paths) >= 2:
            return {"action": "move", "source": paths[0], "destination": paths[1]}
        return {"action": "chat", "reply": "Sebutkan path lengkap file yang dipindah dan folder tujuannya."}
    if re.search(r"\b(salin|copy|gandakan)\b", lower):
        if len(paths) >= 2:
            return {"action": "copy", "source": paths[0], "destination": paths[1]}
        return {"action": "chat", "reply": "Sebutkan path lengkap file yang disalin dan folder tujuannya."}
    directory = "~"
    for name, d in (("desktop", "~/Desktop"), ("documents", "~/Documents"), ("download", "~/Downloads")):
        if name in lower:
            directory = d
            break
    words = [w for w in re.sub(r"[^a-z0-9._ -]+", " ", lower).split() if w not in _STOP and len(w) > 1]
    return {"action": "search", "query": " ".join(words), "directory": directory, "recent": True}


def _format_search(items: List[Dict[str, Any]], directory: Path, query: str) -> str:
    scope = f' untuk "{query}"' if query else ""
    if not items:
        return f"Tidak ada file ditemukan di {directory}{scope}."
    lines = [f"Ketemu {len(items)} file di {directory}{scope} (terbaru dulu):", ""]
    for i, it in enumerate(items, 1):
        lines.append(f"{i}. {it['name']}  ({it.get('modified_at', '')}, {_human_size(it.get('size_bytes', 0))})")
        lines.append(f"   {it['path']}")
    lines += ["", "Mau salin atau pindahkan salah satunya? Sebutkan nomor dan folder tujuannya."]
    return "\n".join(lines)


def _run_search(plan: Dict[str, Any]) -> str:
    search = _TOOLS.get("search")
    if search is None:
        return "Fitur pencarian file belum terpasang di server."
    try:
        directory = _resolve_user_path(plan.get("directory") or "~", must_exist=True, allow_home=True)
    except ValueError as exc:
        return f"Tidak bisa mencari di sana: {exc}"
    query = str(plan.get("query") or "").strip()
    raw = search(query, str(directory), 40, bool(plan.get("recent", True)))
    items = [it for it in raw if not _is_protected(Path(it["path"]))][:12]
    return _format_search(items, directory, query)


def _prepare_copy_move(plan: Dict[str, Any]) -> Tuple[str, Optional[Dict[str, Any]]]:
    action = plan["action"]
    verb = "menyalin" if action == "copy" else "memindahkan"
    try:
        src = _resolve_user_path(plan.get("source"), must_exist=True)
        dest = _resolve_user_path(plan.get("destination"), must_exist=False, allow_home=True)
        target = _plan_destination(src, dest, move=(action == "move"))
    except ValueError as exc:
        return f"Tidak bisa melakukan itu: {exc}", None
    kind = "folder" if src.is_dir() else "file"
    summary = (
        f"Saya siap {verb} {kind} berikut. Tidak ada yang diubah sebelum Anda setuju:\n\n"
        f"{src.name} ({_human_size(_tree_size(src))})\n"
        f"dari: {src.parent}\n"
        f"ke:   {target}\n\n"
        "Pilih Lanjutkan atau Batal (berlaku 15 menit)."
    )
    pending = _new_pending({"type": action, "source": str(src), "destination": str(dest)})
    return summary, {**pending, "summary": summary}


def _run_file_agent(prompt: str, history: List[Dict[str, Any]], model: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    plan: Optional[Dict[str, Any]] = None
    gem_error: Optional[Exception] = None
    try:
        text = gemini_chat.ask_llm(
            prompt=prompt, history=history[-6:], system_instruction=FILE_PLANNER_SYSTEM, model=model, json_mode=True
        )
        plan = _parse_json(text)
    except Exception as exc:  # noqa: BLE001
        gem_error = exc
    if not plan or plan.get("action") not in ("search", "copy", "move", "chat"):
        plan = _rule_plan_file(prompt)
        if plan["action"] == "chat" and gem_error is not None:
            raise gem_error

    action = plan["action"]
    if action == "search":
        return _run_search(plan), None
    if action in ("copy", "move"):
        return _prepare_copy_move(plan)
    return str(plan.get("reply") or "Mau cari, salin, atau pindahkan file apa?"), None


# ---------------------------------------------------------------------------
# Agent Presentasi
# ---------------------------------------------------------------------------

DECK_PLANNER_SYSTEM = (
    "Kamu penyusun kerangka presentasi. Balas HANYA JSON: "
    '{"deck_title":"...","subtitle":"...","slides":[{"title":"...","bullets":["...","..."]}]}. '
    "Buat 4 sampai 8 slide (pembuka, isi, penutup), tiap slide 2 sampai 5 poin singkat (maksimal 14 kata per "
    "poin), berbahasa Indonesia kecuali diminta lain. Jangan mengarang angka atau fakta spesifik; jika data "
    "diperlukan, tulis placeholder seperti [isi data]."
)


def _clean_deck(obj: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    title = str(obj.get("deck_title") or "").strip()[:100]
    slides_in = obj.get("slides")
    if not title or not isinstance(slides_in, list):
        return None
    slides = []
    for s in slides_in[:10]:
        if not isinstance(s, dict) or not str(s.get("title") or "").strip():
            continue
        bullets = [str(b).strip()[:160] for b in (s.get("bullets") or []) if str(b).strip()][:6]
        slides.append({"title": str(s["title"]).strip()[:100], "bullets": bullets})
    if len(slides) < 2:
        return None
    return {"deck_title": title, "subtitle": str(obj.get("subtitle") or "").strip()[:160], "slides": slides}


def _run_deck_agent(prompt: str, history: List[Dict[str, Any]], model: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    text = gemini_chat.ask_llm(
        prompt=prompt, history=history[-4:], system_instruction=DECK_PLANNER_SYSTEM, model=model, json_mode=True
    )
    deck = _clean_deck(_parse_json(text) or {})
    if not deck:
        return "Maaf, saya belum berhasil menyusun kerangka presentasinya. Coba jelaskan topik dan tujuannya sekali lagi.", None

    lower = prompt.lower()
    out_dir = "~/Desktop"
    for name, d in (("documents", "~/Documents"), ("dokumen", "~/Documents"), ("download", "~/Downloads")):
        if name in lower:
            out_dir = d
            break

    outline = [f"Kerangka presentasi: {deck['deck_title']}"]
    if deck["subtitle"]:
        outline.append(deck["subtitle"])
    outline.append("")
    for i, s in enumerate(deck["slides"], 1):
        outline.append(f"{i}. {s['title']}")
        outline += [f"   - {b}" for b in s["bullets"]]

    if _TOOLS.get("deck") is None:
        outline += ["", "Pembuat file .pptx belum terpasang di server, jadi saya hanya bisa menuliskan kerangkanya di sini."]
        return "\n".join(outline), None

    try:
        out_path = _resolve_user_path(out_dir, must_exist=True, allow_home=True)
    except ValueError as exc:
        return f"Tidak bisa membuat presentasi di sana: {exc}", None
    outline += ["", f"Saya akan membuatnya sebagai file .pptx di {out_path}. Lanjutkan? (berlaku 15 menit)"]
    pending = _new_pending({**deck, "type": "deck", "output_dir": str(out_path)})
    summary = "\n".join(outline)
    return summary, {**pending, "summary": summary}


# ---------------------------------------------------------------------------
# Pintu masuk utama untuk /api/chat
# ---------------------------------------------------------------------------

def handle_agent_chat(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    prompt = str(body.get("prompt") or body.get("message") or "").strip()
    if not prompt:
        return 400, {"error": "Prompt tidak boleh kosong."}
    history = body.get("history") if isinstance(body.get("history"), list) else []
    model = str(body.get("model") or gemini_chat.DEFAULT_MODEL).strip() or gemini_chat.DEFAULT_MODEL
    topic = str(body.get("topic") or "").strip()

    requested = str(body.get("agent") or "mia").strip().lower()
    if requested not in AGENTS:
        requested = "mia"

    try:
        chosen = choose_agent(prompt, history, model) if requested == "auto" else requested
        agent = AGENTS[chosen]
        confirm: Optional[Dict[str, Any]] = None
        if agent["kind"] == "tool":
            if agent["tool"] == "file":
                reply, confirm = _run_file_agent(prompt, history, model)
            else:
                reply, confirm = _run_deck_agent(prompt, history, model)
        else:
            system_with_context = _build_persona_system(agent["system"])
            reply = gemini_chat.ask_llm(
                prompt=prompt, history=history, system_instruction=system_with_context, model=model
            )
    except Exception as exc:  # noqa: BLE001
        return 502, {"error": _scrub(str(exc))}

    bond = _sync_after_reply(prompt, reply, topic=topic)
    if requested == "auto" and chosen != "mia":
        reply = f"*[Agent {AGENTS[chosen]['label']}]*\n\n{reply}"
    payload: Dict[str, Any] = {"reply": reply, "response": reply, "text": reply, "agent": chosen}
    if confirm:
        payload["confirm"] = confirm
    limit_stickers(prompt, payload)
    if bond is not None:
        payload["bond"] = bond
    return 200, payload
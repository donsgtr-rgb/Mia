"""Memori jangka panjang lintas thread untuk Mia.

Menyimpan fakta penting, nama panggilan, dan ringkasan interaksi terakhir
di ~/.local/share/mia_assistant/mia_memory.json agar tetap diingat saat + New Chat.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import persona

MEMORY_PATH = Path(os.path.expanduser("~/.local/share/mia_assistant/mia_memory.json"))
_LOCK = threading.Lock()
MAX_FACTS = 30
MAX_RECENT_TOPICS = 8

_NAME_PATTERNS = [
    re.compile(r"\b(?:panggil\s+(?:aku|saya)|nama\s*(?:ku|saya)\s*(?:adalah)?)\s+([A-Za-z][A-Za-z0-9 _-]{1,28})", re.I),
]

_FACT_HINTS = (
    "aku suka", "saya suka", "aku tidak suka", "aku gak suka", "hobiku", "hobi saya",
    "pekerjaanku", "kerjaanku", "aku kerja", "saya kerja", "aku tinggal", "saya tinggal",
    "ulang tahunku", "impianku", "tujuanku", "aku lagi", "aku sedang", "ingat ya", "tolong ingat",
    "favoritku", "makanan favorit", "minuman favorit",
)


def _default_memory() -> Dict[str, Any]:
    return {
        "facts": [],          # list of {"text": str, "updated_at": str}
        "recent_notes": [],   # ringkasan singkat obrolan lintas thread
        "last_summary": "",
        "updated_at": "",
    }


def _load() -> Dict[str, Any]:
    mem = _default_memory()
    try:
        with open(MEMORY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            mem.update({k: data[k] for k in mem if k in data})
    except (OSError, ValueError):
        pass
    if not isinstance(mem["facts"], list):
        mem["facts"] = []
    if not isinstance(mem["recent_notes"], list):
        mem["recent_notes"] = []
    return mem


def _save(mem: Dict[str, Any]) -> None:
    MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(MEMORY_PATH.parent), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(mem, f, ensure_ascii=False, indent=2)
    os.replace(tmp, MEMORY_PATH)


def get_memory() -> Dict[str, Any]:
    with _LOCK:
        return _load()


def _extract_user_name(prompt: str) -> str:
    for pat in _NAME_PATTERNS:
        m = pat.search(prompt)
        if m:
            candidate = re.split(r"[.,!?\n]", m.group(1).strip())[0].strip()
            if 2 <= len(candidate) <= 30:
                return candidate
    return ""


def _add_fact_unlocked(mem: Dict[str, Any], text: str) -> None:
    clean = re.sub(r"\s+", " ", text).strip()[:220]
    if len(clean) < 6:
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    low = clean.lower()
    mem["facts"] = [f for f in mem["facts"] if str(f.get("text", "")).lower() != low]
    mem["facts"].append({"text": clean, "updated_at": now})
    if len(mem["facts"]) > MAX_FACTS:
        mem["facts"] = mem["facts"][-MAX_FACTS:]


def record_turn(prompt: str, reply: str, topic: str = "") -> None:
    """Simpan jejak penting dari percakapan agar terbawa ke thread baru."""
    clean_prompt = re.sub(r"\s+", " ", (prompt or "")).strip()
    if not clean_prompt:
        return

    detected_name = _extract_user_name(clean_prompt)
    if detected_name:
        persona.set_user_name(detected_name)

    with _LOCK:
        mem = _load()
        now = datetime.now().strftime("%Y-%m-%d %H:%M")

        if detected_name:
            _add_fact_unlocked(mem, f"Pengguna minta dipanggil {detected_name}")

        lower = clean_prompt.lower()
        if any(hint in lower for hint in _FACT_HINTS):
            _add_fact_unlocked(mem, f"Pengguna bercerita: {clean_prompt[:180]}")

        note = f"[{now}]" + (f" ({topic})" if topic else "") + f" User: {clean_prompt[:110]}"
        mem["recent_notes"].append(note)
        if len(mem["recent_notes"]) > MAX_RECENT_TOPICS:
            mem["recent_notes"] = mem["recent_notes"][-MAX_RECENT_TOPICS:]

        mem["last_summary"] = f"Obrolan terakhir membahas: {clean_prompt[:140]}"
        mem["updated_at"] = now
        _save(mem)


def memory_instruction() -> str:
    """Blok instruksi memori lintas thread untuk disuntikkan ke system prompt."""
    mem = get_memory()
    facts: List[Dict[str, Any]] = mem.get("facts") or []
    notes: List[str] = mem.get("recent_notes") or []
    last_summary = str(mem.get("last_summary") or "").strip()

    if not facts and not notes and not last_summary:
        return ""

    lines = [
        "\n\n[Memori lintas percakapan]",
        "Meskipun pengguna membuka tab/chat baru, kamu TETAP mengingat hubungan dan riwayat kalian sebelumnya:",
    ]
    if facts:
        lines.append("Fakta tentang pengguna:")
        for item in facts[-12:]:
            txt = str(item.get("text") or "").strip()
            if txt:
                lines.append(f"- {txt}")
    if notes:
        lines.append("Jejak topik obrolan sebelumnya:")
        for n in notes[-5:]:
            lines.append(f"- {n}")
    elif last_summary:
        lines.append(f"- {last_summary}")

    lines.append("Gunakan memori ini secara natural agar percakapan terasa berkesinambungan dari chat sebelumnya.")
    return "\n".join(lines)
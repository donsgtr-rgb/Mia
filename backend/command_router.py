from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any

from backend.deck_maker import create_presentation_deck
from backend.file_tools import copy_file, move_file, search_files

GEMINI_MODEL = "gemini-3.1-flash-lite"
GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    f"{GEMINI_MODEL}:generateContent"
)


def _rule_based_plan(prompt: str) -> dict[str, Any]:
    lower = prompt.lower().strip()

    if any(k in lower for k in ["deck", "presentasi", "slide", "pptx"]):
        topic_match = re.search(
            r"(?:tentang|mengenai|soal|topik)\s+(.+)$", prompt, re.IGNORECASE
        )
        topic = topic_match.group(1).strip() if topic_match else prompt.strip()
        title = topic[:60].title() if topic else "Presentasi Otomatis"
        return {
            "action": "create_deck",
            "args": {
                "deck_title": title,
                "subtitle": f"Dibuat dari perintah: {prompt.strip()[:80]}",
                "output_dir": "~/Desktop",
                "slides": [
                    {
                        "title": "Ringkasan Topik",
                        "bullets": [
                            f"Fokus utama: {title}",
                            "Disusun otomatis oleh Asisten macOS",
                        ],
                    },
                    {
                        "title": "Poin & Langkah Eksekusi",
                        "bullets": [
                            "Tentukan target hasil dan prioritas utama",
                            "Review draf slide sebelum presentasi",
                        ],
                    },
                ],
            },
        }

    if any(k in lower for k in ["pindah", "pindahkan", "move"]):
        paths = re.findall(r"(~[^\s\"']+|/[^\s\"']+)", prompt)
        if len(paths) >= 2:
            return {
                "action": "move_file",
                "args": {"source_path": paths[0], "dest_dir_or_file": paths[1]},
            }
        src = paths[0] if paths else ""
        dst = (
            "~/Desktop"
            if "desktop" in lower
            else ("~/Documents" if "documents" in lower else "~/Downloads")
        )
        return {
            "action": "move_file",
            "args": {"source_path": src, "dest_dir_or_file": dst},
        }

    if any(k in lower for k in ["salin", "copy", "gandakan"]):
        paths = re.findall(r"(~[^\s\"']+|/[^\s\"']+)", prompt)
        if len(paths) >= 2:
            return {
                "action": "copy_file",
                "args": {"source_path": paths[0], "dest_dir_or_file": paths[1]},
            }
        src = paths[0] if paths else ""
        dst = "~/Desktop" if "desktop" in lower else "~/Documents"
        return {
            "action": "copy_file",
            "args": {"source_path": src, "dest_dir_or_file": dst},
        }

    if re.match(r"^(cari|carikan|temukan|search)\b", lower):
        search_dir = "~/Documents"
        if "desktop" in lower:
            search_dir = "~/Desktop"
        elif "downloads" in lower or "download" in lower:
            search_dir = "~/Downloads"

        cleaned_q = re.sub(
            r"\b(cari|carikan|temukan|search|file|di|dalam|folder|desktop|documents|downloads|download)\b",
            " ",
            lower,
        )
        query = re.sub(r"\s+", " ", cleaned_q).strip()
        return {
            "action": "search_files",
            "args": {
                "query": query,
                "search_dir": search_dir,
                "max_results": 20,
            },
        }

    return {
        "action": "answer_question",
        "args": {"question": prompt.strip()},
    }


def _call_gemini(payload: dict[str, Any], api_key: str, timeout: int = 45) -> dict[str, Any]:
    url = f"{GEMINI_ENDPOINT}?key={api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
        data = json.loads(raw)
        candidates = data.get("candidates") or []
        parts = (
            candidates[0]
            .get("content", {})
            .get("parts", [])
        ) if candidates else []
        text = "".join(
            str(p.get("text", "")) for p in parts if isinstance(p, dict)
        ).strip()
        if not text:
            return {"ok": False, "error": "Gemini mengembalikan respons kosong."}
        return {"ok": True, "text": text}
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8")
        except Exception:  # noqa: BLE001
            detail = ""
        msg = f"HTTP Error {exc.code}: {exc.reason}"
        if detail:
            msg = f"{msg} — {detail[:240]}"
        return {"ok": False, "error": f"Gagal menghubungi Gemini API: {msg}"}
    except TimeoutError:
        return {
            "ok": False,
            "error": "Gagal menghubungi Gemini API: Waktu tunggu habis (read operation timed out).",
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"Gagal menghubungi Gemini API: {exc}"}


def _gemini_plan(prompt: str, api_key: str) -> dict[str, Any] | None:
    system_instruction = (
        "Kamu adalah router perintah untuk asisten macOS. Kembalikan HANYA JSON valid "
        "dengan format {\"action\": \"search_files|copy_file|move_file|create_deck|answer_question\", \"args\": {...}}. "
        "Gunakan answer_question dengan {\"question\": \"...\"} jika pengguna bertanya, menyapa, atau berdiskusi umum "
        "yang bukan perintah mencari/menyalin/memindahkan file atau membuat presentasi (.pptx). "
        "Untuk create_deck, sertakan deck_title, subtitle, output_dir (default \"~/Desktop\"), dan "
        "slides (list objek berisi title dan bullets list of string)."
    )
    payload = {
        "contents": [
            {"parts": [{"text": f"{system_instruction}\n\nPerintah: {prompt}"}]}
        ],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    res = _call_gemini(payload, api_key, timeout=45)
    if not res.get("ok"):
        return None

    try:
        parsed = json.loads(str(res["text"]))
        if isinstance(parsed, dict) and "action" in parsed and "args" in parsed:
            return parsed
    except Exception:  # noqa: BLE001
        return None
    return None


def _gemini_answer(question: str, api_key: str) -> dict[str, Any]:
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Jawablah pertanyaan berikut dengan jelas, ringkas, dan membantu dalam bahasa Indonesia.\n\n"
                            f"Pertanyaan: {question}"
                        )
                    }
                ]
            }
        ]
    }
    res = _call_gemini(payload, api_key, timeout=45)
    if not res.get("ok"):
        return {"ok": False, "error": res.get("error", "Gagal menjawab pertanyaan.")}
    return {"ok": True, "answer": str(res["text"]).strip()}


def execute_command(prompt: str) -> dict[str, Any]:
    if not prompt or not prompt.strip():
        return {"ok": False, "error": "Perintah tidak boleh kosong."}

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    plan = _rule_based_plan(prompt)
    if plan is None:
        plan = _rule_based_plan(prompt)

    action = plan.get("action")
    args = plan.get("args") or {}

    if action == "search_files":
        res = search_files(
            query=str(args.get("query", "")),
            search_dir=str(args.get("search_dir", "~/Documents")),
            extensions=args.get("extensions"),
            max_results=int(args.get("max_results", 20)),
        )
    elif action == "copy_file":
        res = copy_file(
            source_path=str(args.get("source_path", "")),
            dest_dir_or_file=str(args.get("dest_dir_or_file", "~/Desktop")),
            overwrite=bool(args.get("overwrite", False)),
        )
    elif action == "move_file":
        res = move_file(
            source_path=str(args.get("source_path", "")),
            dest_dir_or_file=str(args.get("dest_dir_or_file", "~/Desktop")),
            overwrite=bool(args.get("overwrite", False)),
        )
    elif action == "create_deck":
        res = create_presentation_deck(
            deck_title=str(args.get("deck_title", "Presentasi Asisten")),
            subtitle=str(args.get("subtitle", "")),
            slides=list(args.get("slides") or []),
            output_dir=str(args.get("output_dir", "~/Desktop")),
            filename=args.get("filename"),
        )
    elif action == "answer_question":
        q = str(args.get("question") or prompt).strip()
        if not api_key:
            return {
                "ok": False,
                "action": action,
                "error": "GEMINI_API_KEY belum diatur di environment. Set GEMINI_API_KEY sebelum menjalankan server.",
            }
        res = _gemini_answer(q, api_key)
        if not res.get("ok"):
            return {
                "ok": False,
                "action": action,
                "error": res.get("error", "Gagal menjawab pertanyaan."),
            }
        return {
            "ok": True,
            "action": action,
            "answer": res["answer"],
            "result": res,
        }
    else:
        return {"ok": False, "error": f"Aksi tidak didukung: {action}", "plan": plan}

    return {"ok": True, "action": action, "plan": plan, "result": res}

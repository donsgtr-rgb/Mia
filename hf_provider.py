"""
hf_provider.py — Hugging Face Inference Providers untuk server Mia.

Tanpa dependensi tambahan (hanya library bawaan Python).
Token TIDAK boleh ditaruh di index.html; simpan di environment server:

    export HF_TOKEN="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"        # token dengan izin "Make calls to Inference Providers"
    export HF_MODEL="openai/gpt-oss-120b"  # opsional, model bawaan

Nama model boleh diberi akhiran kebijakan/penyedia, misalnya:
    openai/gpt-oss-120b:fastest   openai/gpt-oss-120b:cheapest   openai/gpt-oss-120b:groq
"""
import http.client
import json
import os
import urllib.error
import urllib.request

HF_URL = "https://router.huggingface.co/v1/chat/completions"
DEFAULT_MODEL = os.environ.get("HF_MODEL", "openai/gpt-oss-120b")


class HFError(Exception):
    """Pesan error sudah berbahasa Indonesia dan aman ditampilkan ke pengguna."""


def build_messages(message, history=None, system=None):
    """Ubah format Mia ({role, text}) menjadi format chat completion."""
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    for m in history or []:
        role = "assistant" if m.get("role") == "assistant" else "user"
        text = str(m.get("text") or m.get("content") or "").strip()
        if text:
            msgs.append({"role": role, "content": text})
    msgs.append({"role": "user", "content": message})
    return msgs


def _explain(code, raw):
    try:
        detail = json.loads(raw).get("error")
        detail = detail.get("message") if isinstance(detail, dict) else detail
    except Exception:
        detail = raw.decode("utf-8", "replace")[:200] if raw else ""
    table = {
        401: "Token Hugging Face tidak valid atau tidak punya izin Inference Providers.",
        402: "Kredit Hugging Face habis. Cek pemakaian dan tagihan di akun Hugging Face.",
        403: "Token tidak diizinkan memakai model ini.",
        404: "Model tidak ditemukan atau belum tersedia di Inference Providers.",
        429: "Terlalu banyak permintaan ke Hugging Face. Coba lagi sebentar.",
    }
    base = table.get(code, f"Hugging Face membalas error {code}.")
    return f"{base} ({detail})" if detail and code not in table else base


def _open(messages, model, stream, max_tokens, temperature, timeout):
    token = os.environ.get("HF_TOKEN", "").strip()
    if not token:
        raise HFError("HF_TOKEN belum diatur di server Mia.")
    body = {
        "model": model or DEFAULT_MODEL,
        "messages": messages,
        "stream": stream,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    req = urllib.request.Request(
        HF_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise HFError(_explain(e.code, e.read())) from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise HFError(f"Tidak bisa menghubungi Hugging Face: {getattr(e, 'reason', e)}") from None


def hf_chat(messages, model=None, max_tokens=1024, temperature=0.7, timeout=60):
    """Satu jawaban utuh (untuk endpoint /api/chat)."""
    with _open(messages, model, False, max_tokens, temperature, timeout) as resp:
        try:
            data = json.load(resp)
        except (OSError, http.client.HTTPException, ValueError):
            raise HFError("Balasan dari Hugging Face terputus atau rusak.") from None
    try:
        return (data["choices"][0]["message"].get("content") or "").strip()
    except (KeyError, IndexError, TypeError):
        raise HFError("Balasan Hugging Face tidak sesuai format yang diharapkan.") from None


def hf_chat_stream(messages, model=None, max_tokens=1024, temperature=0.7, timeout=60):
    """Generator potongan teks (delta) dari Hugging Face (SSE)."""
    with _open(messages, model, True, max_tokens, temperature, timeout) as resp:
        finished = False  # True kalau ada [DONE] atau finish_reason; kalau tidak, balasan terpotong
        try:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    finished = True
                    break
                try:
                    choices = json.loads(data).get("choices") or []
                except json.JSONDecodeError:
                    continue
                if choices:
                    if choices[0].get("finish_reason"):
                        finished = True
                    delta = (choices[0].get("delta") or {}).get("content")
                    if delta:
                        yield delta
        except (OSError, http.client.HTTPException):
            # Hanya error BACA dari Hugging Face yang masuk sini; error dari penerima potongan
            # (mis. tombol Stop) terjadi di luar generator ini dan tetap diteruskan apa adanya.
            raise HFError("Koneksi ke Hugging Face terputus di tengah balasan.") from None
        if not finished:
            raise HFError("Balasan dari Hugging Face terpotong di tengah jalan.")


def hf_configured():
    """True kalau HF_TOKEN sudah diatur (untuk provider_status / pilihan mode)."""
    return bool(os.environ.get("HF_TOKEN", "").strip())


def hf_generate(messages, model=None, on_delta=None, max_tokens=1024, temperature=0.7, timeout=60):
    """
    Cocok dengan mekanisme server.py (set_stream): panggil on_delta(teks) untuk tiap potongan,
    lalu kembalikan teks lengkap.
    Kalau on_delta melempar OSError (pengguna menekan Stop dan koneksi putus), pembacaan dari
    Hugging Face langsung dihentikan, koneksinya ditutup, dan errornya diteruskan ke pemanggil.
    """
    parts = []
    gen = hf_chat_stream(messages, model, max_tokens, temperature, timeout)
    try:
        for piece in gen:
            parts.append(piece)
            if on_delta:
                on_delta(piece)
    finally:
        gen.close()  # pastikan koneksi ke Hugging Face ditutup
    return "".join(parts).strip()


def mia_ndjson_stream(message, history=None, system=None, model=None, **kw):
    """
    Generator baris NDJSON persis seperti yang dibaca index.html dari /api/chat/stream:
        {"delta": "..."}\\n   ... berkali-kali
        {"done": 200, "payload": {"reply": "<teks lengkap>"}}\\n
    Kalau gagal:  {"done": 502, "payload": {"error": "<pesan>"}}\\n
    Kirim dengan Content-Type: application/x-ndjson
    """
    full = []
    try:
        for piece in hf_chat_stream(build_messages(message, history, system), model, **kw):
            full.append(piece)
            yield json.dumps({"delta": piece}, ensure_ascii=False) + "\n"
        yield json.dumps({"done": 200, "payload": {"reply": "".join(full)}}, ensure_ascii=False) + "\n"
    except HFError as e:
        yield json.dumps({"done": 502, "payload": {"error": str(e)}}, ensure_ascii=False) + "\n"

"""
image_provider.py — Provider generate image untuk server Mia.

Tanpa dependensi tambahan (hanya library bawaan Python).
Simpan kredensial dan endpoint di environment server:

    export IMAGE_API_URL="https://endpoint-api-gambar-anda"
    export IMAGE_API_KEY="kunci_api_anda"          # opsional jika endpoint tidak butuh auth
    export IMAGE_MODEL="nama-model-gambar"         # opsional
"""
import base64
import json
import os
import urllib.error
import urllib.request


class ImageProviderError(Exception):
    """Pesan error sudah berbahasa Indonesia dan aman ditampilkan ke pengguna."""


def image_configured() -> bool:
    """True kalau IMAGE_API_URL sudah diatur."""
    return bool(os.environ.get("IMAGE_API_URL", "").strip())


def generate_image(
    prompt: str,
    width: int = 768,
    height: int = 768,
    timeout: int = 120,
) -> dict:
    """
    Kirim permintaan generate image ke endpoint yang dikonfigurasi.

    Mengembalikan dict:
      - {"kind": "bytes", "data": b"...", "ext": "png"}
      - {"kind": "url", "url": "https://..."}
    """
    cleaned_prompt = (prompt or "").strip()
    if not cleaned_prompt:
        raise ImageProviderError("Prompt gambar tidak boleh kosong.")

    url = os.environ.get("IMAGE_API_URL", "").strip()
    if not url:
        raise ImageProviderError("IMAGE_API_URL belum diatur di server Mia.")

    api_key = os.environ.get("IMAGE_API_KEY", "").strip()
    model = os.environ.get("IMAGE_MODEL", "").strip()

    payload = {
        "prompt": cleaned_prompt,
        "width": int(width),
        "height": int(height),
    }
    if model:
        payload["model"] = model

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_type = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.read()
    except urllib.error.HTTPError as e:
        raise ImageProviderError(f"Layanan gambar mengembalikan error HTTP {e.code}.") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise ImageProviderError(f"Gagal menghubungi layanan gambar: {getattr(e, 'reason', e)}") from None

    if content_type.startswith("image/"):
        ext = "jpg" if ("jpeg" in content_type or "jpg" in content_type) else "png"
        return {"kind": "bytes", "data": raw, "ext": ext}

    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise ImageProviderError("Format respons dari layanan gambar tidak dikenali.") from None

    first_item = (data.get("data") or [{}])[0] if isinstance(data.get("data"), list) else {}
    img_url = data.get("url") or data.get("image_url") or first_item.get("url")
    if img_url:
        return {"kind": "url", "url": img_url}

    b64_str = (
        data.get("image_base64")
        or data.get("image")
        or first_item.get("b64_json")
        or first_item.get("base64")
    )
    if b64_str:
        if "," in b64_str and b64_str.lstrip().startswith("data:"):
            b64_str = b64_str.split(",", 1)[1]
        try:
            return {"kind": "bytes", "data": base64.b64decode(b64_str), "ext": "png"}
        except Exception:
            raise ImageProviderError("Gagal mendekode data gambar base64.") from None

    raise ImageProviderError("Respons layanan gambar tidak memuat URL maupun data gambar.")
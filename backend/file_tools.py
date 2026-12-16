from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any


DEFAULT_ALLOWED_ROOTS: list[Path] = [
    Path.home() / "Documents",
    Path.home() / "Desktop",
    Path.home() / "Downloads",
]


class FileToolError(Exception):
    """Error khusus untuk operasi file yang tidak valid atau di luar batas aman."""


def _resolve_safe_path(
    raw_path: str,
    allowed_roots: list[Path] | None = None,
    must_exist: bool = True,
) -> Path:
    roots = [r.expanduser().resolve() for r in (allowed_roots or DEFAULT_ALLOWED_ROOTS)]
    candidate = Path(raw_path).expanduser().resolve()

    is_allowed = any(
        candidate == root or root in candidate.parents
        for root in roots
    )
    if not is_allowed:
        allowed_str = ", ".join(str(r) for r in roots)
        raise FileToolError(
            f"Akses ditolak: '{candidate}' berada di luar folder yang diizinkan ({allowed_str})."
        )

    if must_exist and not candidate.exists():
        raise FileToolError(f"Path tidak ditemukan: '{candidate}'.")

    return candidate


def search_files(
    query: str,
    search_dir: str = "~/Documents",
    extensions: list[str] | None = None,
    max_results: int = 30,
    allowed_roots: list[Path] | None = None,
) -> dict[str, Any]:
    """Cari file berdasarkan kata kunci nama file dan/atau ekstensi (mis. ['.pdf', '.pptx'])."""
    root = _resolve_safe_path(search_dir, allowed_roots=allowed_roots, must_exist=True)
    q = query.strip().lower()
    normalized_exts = {
        ext.lower() if ext.startswith(".") else f".{ext.lower()}"
        for ext in (extensions or [])
    }

    matches: list[dict[str, Any]] = []
    skipped_dirs = {".git", "node_modules", "__pycache__", ".Trash", "Library"}

    for current_root, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skipped_dirs and not d.startswith(".")]

        for filename in filenames:
            if filename.startswith("."):
                continue

            full_path = Path(current_root) / filename
            ext = full_path.suffix.lower()

            if normalized_exts and ext not in normalized_exts:
                continue
            if q and q not in filename.lower():
                continue

            try:
                stat = full_path.stat()
                matches.append(
                    {
                        "name": filename,
                        "path": str(full_path),
                        "size_bytes": stat.st_size,
                        "modified_ts": stat.st_mtime,
                    }
                )
            except OSError:
                continue

            if len(matches) >= max_results:
                return {
                    "ok": True,
                    "query": query,
                    "search_dir": str(root),
                    "truncated": True,
                    "count": len(matches),
                    "results": matches,
                }

    return {
        "ok": True,
        "query": query,
        "search_dir": str(root),
        "truncated": False,
        "count": len(matches),
        "results": matches,
    }


def copy_file(
    source_path: str,
    dest_dir_or_file: str,
    overwrite: bool = False,
    allowed_roots: list[Path] | None = None,
) -> dict[str, Any]:
    """Salin file ke folder tujuan atau nama file tujuan baru."""
    src = _resolve_safe_path(source_path, allowed_roots=allowed_roots, must_exist=True)
    if not src.is_file():
        raise FileToolError(f"Sumber bukan file: '{src}'.")

    dst_raw = _resolve_safe_path(dest_dir_or_file, allowed_roots=allowed_roots, must_exist=False)
    if dst_raw.exists() and dst_raw.is_dir():
        dst = dst_raw / src.name
    elif str(dest_dir_or_file).endswith(("/", "\\")):
        dst = dst_raw / src.name
    else:
        dst = dst_raw

    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and not overwrite:
        raise FileToolError(f"File tujuan sudah ada: '{dst}'. Set overwrite=True bila ingin menimpa.")

    shutil.copy2(src, dst)
    return {
        "ok": True,
        "action": "copy",
        "source": str(src),
        "destination": str(dst),
    }


def move_file(
    source_path: str,
    dest_dir_or_file: str,
    overwrite: bool = False,
    allowed_roots: list[Path] | None = None,
) -> dict[str, Any]:
    """Pindahkan file ke folder tujuan atau ganti nama/lokasi di folder yang diizinkan."""
    src = _resolve_safe_path(source_path, allowed_roots=allowed_roots, must_exist=True)
    if not src.is_file():
        raise FileToolError(f"Sumber bukan file: '{src}'.")

    dst_raw = _resolve_safe_path(dest_dir_or_file, allowed_roots=allowed_roots, must_exist=False)
    if dst_raw.exists() and dst_raw.is_dir():
        dst = dst_raw / src.name
    elif str(dest_dir_or_file).endswith(("/", "\\")):
        dst = dst_raw / src.name
    else:
        dst = dst_raw

    if src == dst:
        return {
            "ok": True,
            "action": "move",
            "source": str(src),
            "destination": str(dst),
            "note": "Sumber dan tujuan sama.",
        }

    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        if not overwrite:
            raise FileToolError(
                f"File tujuan sudah ada: '{dst}'. Set overwrite=True bila ingin menimpa."
            )
        dst.unlink()

    shutil.move(str(src), str(dst))
    return {
        "ok": True,
        "action": "move",
        "source": str(src),
        "destination": str(dst),
    }
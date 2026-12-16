from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt


class DeckMakerError(Exception):
    """Error saat menyusun file presentasi."""


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]+', "_", name).strip()
    return cleaned or "presentasi_asisten"


def create_presentation_deck(
    deck_title: str,
    slides: list[dict[str, Any]],
    subtitle: str = "",
    output_dir: str = "~/Desktop",
    filename: str | None = None,
) -> dict[str, Any]:
    """Buat deck presentasi (.pptx) dari daftar slide dan simpan ke folder output."""
    if not deck_title.strip():
        raise DeckMakerError("Judul presentasi (deck_title) tidak boleh kosong.")
    if not slides:
        raise DeckMakerError("Minimal harus ada 1 slide pada parameter 'slides'.")

    out_dir = Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    base_name = _sanitize_filename(filename or deck_title)
    if not base_name.lower().endswith(".pptx"):
        base_name = f"{base_name}.pptx"
    out_path = out_dir / base_name

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # Slide 1: Judul
    title_slide = prs.slides.add_slide(prs.slide_layouts[0])
    if title_slide.shapes.title:
        title_slide.shapes.title.text = deck_title.strip()
        for p in title_slide.shapes.title.text_frame.paragraphs:
            for r in p.runs:
                r.font.size = Pt(40)
                r.font.bold = True
                r.font.color.rgb = RGBColor(25, 35, 50)

    if len(title_slide.placeholders) > 1:
        sub_placeholder = title_slide.placeholders[1]
        sub_placeholder.text = subtitle.strip() if subtitle else "Dibuat oleh Asisten macOS"

    # Slide Konten
    for item in slides:
        slide_title = str(item.get("title", "Bagian")).strip() or "Bagian"
        bullets = item.get("bullets") or []
        notes = item.get("speaker_notes")

        slide = prs.slides.add_slide(prs.slide_layouts[1])
        if slide.shapes.title:
            slide.shapes.title.text = slide_title
            for p in slide.shapes.title.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(28)
                    r.font.bold = True
                    r.font.color.rgb = RGBColor(25, 35, 50)

        body_placeholder = slide.placeholders[1]
        tf = body_placeholder.text_frame
        tf.clear()

        valid_bullets = [str(b).strip() for b in bullets if str(b).strip()]
        if not valid_bullets:
            valid_bullets = ["Ringkasan poin utama."]

        for idx, bullet_text in enumerate(valid_bullets):
            p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
            p.text = bullet_text
            p.level = 0
            p.space_after = Pt(12)
            for r in p.runs:
                r.font.size = Pt(20)
                r.font.color.rgb = RGBColor(45, 55, 72)

        if notes:
            notes_slide = slide.notes_slide
            notes_slide.notes_text_frame.text = str(notes).strip()

    prs.save(str(out_path))
    return {
        "ok": True,
        "file_path": str(out_path),
        "total_slides": len(prs.slides),
    }
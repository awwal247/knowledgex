from __future__ import annotations

import io

from . import Segment


def extract_pptx(data: bytes, filename: str) -> list[Segment]:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    segments: list[Segment] = []
    for number, slide in enumerate(prs.slides, start=1):
        parts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                text = "\n".join(p.text for p in shape.text_frame.paragraphs).strip()
                if text:
                    parts.append(text)
            elif getattr(shape, "has_table", False) and shape.has_table:
                rows = [
                    " | ".join(cell.text.strip() for cell in row.cells) for row in shape.table.rows
                ]
                parts.append("\n".join(rows))
        notes = ""
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text.strip()
        if notes:
            parts.append("Speaker notes: " + notes)
        text = "\n\n".join(parts).strip()
        if text:
            segments.append(
                Segment(
                    text=text,
                    page_number=number,
                    metadata={"filename": filename, "slide": number},
                )
            )
    return segments


def extract_odp(data: bytes, filename: str) -> list[Segment]:
    from odf import teletype, text as odf_text
    from odf import draw
    from odf.opendocument import load

    doc = load(io.BytesIO(data))
    segments: list[Segment] = []
    for number, page in enumerate(doc.getElementsByType(draw.Page), start=1):
        paragraphs = [
            teletype.extractText(p).strip()
            for p in page.getElementsByType(odf_text.P)
            if teletype.extractText(p).strip()
        ]
        if paragraphs:
            segments.append(
                Segment(
                    text="\n".join(paragraphs),
                    page_number=number,
                    metadata={"filename": filename, "slide": number},
                )
            )
    return segments

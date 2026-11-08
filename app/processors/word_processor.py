from __future__ import annotations

import io
import re

from . import Segment, decode_text

SECTION_FLUSH_CHARS = 3000


def extract_docx(data: bytes, filename: str) -> list[Segment]:
    import docx

    document = docx.Document(io.BytesIO(data))
    segments: list[Segment] = []
    section = "Introduction"
    buffer: list[str] = []
    size = 0

    def flush():
        nonlocal buffer, size
        text = "\n".join(buffer).strip()
        if text:
            segments.append(Segment(text=text, metadata={"filename": filename, "section": section}))
        buffer, size = [], 0

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name or "").lower() if paragraph.style is not None else ""
        if style.startswith("heading") or style == "title":
            flush()
            section = text[:120]
            buffer.append(text)
            continue
        buffer.append(text)
        size += len(text)
        if size >= SECTION_FLUSH_CHARS:
            flush()
    flush()

    for t_index, table in enumerate(document.tables, start=1):
        rows = []
        for row in table.rows:
            rows.append(" | ".join(cell.text.strip().replace("\n", " ") for cell in row.cells))
        text = "\n".join(rows).strip()
        if text:
            segments.append(
                Segment(text=text, metadata={"filename": filename, "section": f"Table {t_index}", "kind": "table"})
            )
    return segments


def extract_odt(data: bytes, filename: str) -> list[Segment]:
    from odf import teletype, text as odf_text
    from odf.opendocument import load

    doc = load(io.BytesIO(data))
    paragraphs = []
    for element in doc.getElementsByType(odf_text.P) + doc.getElementsByType(odf_text.H):
        value = teletype.extractText(element).strip()
        if value:
            paragraphs.append(value)
    return _chunk_paragraphs(paragraphs, filename)


def extract_rtf(data: bytes, filename: str) -> list[Segment]:
    """Minimal RTF text extraction: strips control words and groups."""
    raw = decode_text(data)
    raw = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes.fromhex(m.group(1)).decode("latin-1"), raw)
    raw = re.sub(r"\\par[d]?", "\n", raw)
    raw = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", raw)
    raw = re.sub(r"[{}]", "", raw)
    return _chunk_paragraphs([p.strip() for p in raw.splitlines() if p.strip()], filename)


def extract_text(data: bytes, filename: str) -> list[Segment]:
    text = decode_text(data)
    return _chunk_paragraphs([p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()], filename)


def _chunk_paragraphs(paragraphs: list[str], filename: str) -> list[Segment]:
    segments: list[Segment] = []
    buffer: list[str] = []
    size = 0
    for p in paragraphs:
        buffer.append(p)
        size += len(p)
        if size >= SECTION_FLUSH_CHARS:
            segments.append(Segment(text="\n\n".join(buffer), metadata={"filename": filename}))
            buffer, size = [], 0
    if buffer:
        segments.append(Segment(text="\n\n".join(buffer), metadata={"filename": filename}))
    return segments

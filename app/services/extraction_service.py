"""Extraction dispatcher.

Callers must only pass bytes that already passed document_verification_service.
`extract_document` refuses to run without an eligible verification report.
"""
from __future__ import annotations

import json
import re

from ..processors import Segment, decode_text
from ..processors import (
    archive_processor,
    image_ocr_processor,
    pdf_processor,
    presentation_processor,
    spreadsheet_processor,
    word_processor,
)


class ExtractionError(RuntimeError):
    pass


def _extract_html(data: bytes, filename: str) -> list[Segment]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(decode_text(data), "lxml")
    for tag in soup(["script", "style", "noscript", "iframe", "object", "embed"]):
        tag.decompose()
    text = soup.get_text("\n")
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    return word_processor._chunk_paragraphs(paragraphs, filename)


def _extract_json(data: bytes, filename: str) -> list[Segment]:
    text = decode_text(data)
    try:
        pretty = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
    except ValueError:
        pretty = text
    return word_processor._chunk_paragraphs(pretty.split("\n\n") if "\n\n" in pretty else [pretty], filename)


def _extract_xml(data: bytes, filename: str) -> list[Segment]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(decode_text(data), "xml")
    return word_processor._chunk_paragraphs([soup.get_text("\n").strip()], filename)


def _legacy(ext: str):
    """DOC/XLS/PPT: converted via LibreOffice when installed (handled by conversion service)."""

    def run(data: bytes, filename: str) -> list[Segment]:
        if ext == "xls":
            return spreadsheet_processor.extract_xls(data, filename)
        from .conversion_service import convert_legacy_office

        converted, new_ext = convert_legacy_office(data, ext)
        return _DISPATCH[new_ext](converted, filename)

    return run


_DISPATCH = {
    "pdf": pdf_processor.extract,
    "docx": word_processor.extract_docx,
    "odt": word_processor.extract_odt,
    "rtf": word_processor.extract_rtf,
    "txt": word_processor.extract_text,
    "md": word_processor.extract_text,
    "pptx": presentation_processor.extract_pptx,
    "odp": presentation_processor.extract_odp,
    "xlsx": spreadsheet_processor.extract_xlsx,
    "ods": spreadsheet_processor.extract_ods,
    "csv": spreadsheet_processor.extract_csv,
    "json": _extract_json,
    "xml": _extract_xml,
    "html": _extract_html,
    "png": image_ocr_processor.extract,
    "jpg": image_ocr_processor.extract,
    "jpeg": image_ocr_processor.extract,
    "tiff": image_ocr_processor.extract,
    "doc": _legacy("doc"),
    "xls": _legacy("xls"),
    "ppt": _legacy("ppt"),
}


def extract_member(data: bytes, filename: str, ext: str) -> list[Segment]:
    handler = _DISPATCH.get(ext)
    if handler is None:
        raise ExtractionError(f"No extractor for .{ext}")
    return handler(data, filename)


def extract_document(
    data: bytes, filename: str, ext: str, report: dict, *, config: dict, scanner=None
) -> tuple[list[Segment], list[dict]]:
    """Return (segments, archive_member_reports)."""
    if not report or not report.get("eligible"):
        raise ExtractionError("Unverified documents cannot be processed.")
    if report.get("sha256") is None:
        raise ExtractionError("Verification report is incomplete.")

    if ext == "zip":
        return archive_processor.extract(
            data, filename, config=config, scanner=scanner, extract_member=extract_member
        )
    return extract_member(data, filename, ext), []

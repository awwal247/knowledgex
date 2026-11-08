from __future__ import annotations

import io

from . import Segment

MAX_PAGES = 500


def extract(data: bytes, filename: str) -> list[Segment]:
    import fitz  # PyMuPDF

    segments: list[Segment] = []
    with fitz.open(stream=data, filetype="pdf") as pdf:
        if pdf.needs_pass or pdf.is_encrypted:
            raise ValueError("PDF is encrypted")
        for index, page in enumerate(pdf):
            if index >= MAX_PAGES:
                break
            text = page.get_text("text").strip()
            if not text:
                text = _ocr_page(page)
            if text:
                segments.append(
                    Segment(text=text, page_number=index + 1, metadata={"filename": filename})
                )
    return segments


def _ocr_page(page) -> str:
    """OCR scanned pages when Tesseract is installed; otherwise return nothing."""
    try:
        import pytesseract
        from PIL import Image

        pix = page.get_pixmap(dpi=200)
        image = Image.open(io.BytesIO(pix.tobytes("png")))
        return pytesseract.image_to_string(image).strip()
    except Exception:
        return ""

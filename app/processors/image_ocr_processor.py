from __future__ import annotations

import io

from . import Segment


def extract(data: bytes, filename: str) -> list[Segment]:
    """OCR an image. Requires Tesseract on the server; raises a clear error if missing."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("OCR is not installed on this server") from exc

    with Image.open(io.BytesIO(data)) as image:
        image = image.convert("RGB")
        try:
            text = pytesseract.image_to_string(image).strip()
        except pytesseract.TesseractNotFoundError as exc:
            raise RuntimeError("Tesseract OCR is not installed on this server") from exc
    if not text:
        return []
    return [Segment(text=text, page_number=1, metadata={"filename": filename, "ocr": True})]

"""Document processors.

Each processor turns verified bytes into a list of Segments that carry source
metadata (page, sheet, slide, section). Processors never execute document
content, never follow links, and ignore macros and embedded objects.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Segment:
    text: str
    page_number: int | None = None
    metadata: dict = field(default_factory=dict)


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return data.decode("utf-8", errors="replace")

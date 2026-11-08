"""Meaningful chunking with overlap and preserved source metadata."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..processors import Segment

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass
class Chunk:
    text: str
    page_number: int | None
    metadata: dict = field(default_factory=dict)


def _split_long(text: str, size: int) -> list[str]:
    """Split an over-long block on paragraph, then sentence, then hard-wrap boundaries."""
    if len(text) <= size:
        return [text]
    pieces: list[str] = []
    current = ""
    for paragraph in re.split(r"\n{2,}", text):
        if len(paragraph) > size:
            parts = _SENTENCE_END.split(paragraph)
        else:
            parts = [paragraph]
        for part in parts:
            while len(part) > size:  # no sentence boundary: hard wrap
                if current:
                    pieces.append(current)
                    current = ""
                pieces.append(part[:size])
                part = part[size:]
            if len(current) + len(part) + 2 > size and current:
                pieces.append(current)
                current = part
            else:
                current = f"{current}\n\n{part}" if current else part
    if current:
        pieces.append(current)
    return pieces


def chunk_segments(segments: list[Segment], size: int = 1200, overlap: int = 150) -> list[Chunk]:
    """Chunk each segment independently so page/sheet/slide metadata stays accurate.

    Short segments (a slide, a spreadsheet block) are kept whole. Overlap is
    applied only between consecutive pieces of the same split segment.
    """
    chunks: list[Chunk] = []
    for segment in segments:
        text = segment.text.strip()
        if not text:
            continue
        pieces = _split_long(text, size)
        for i, piece in enumerate(pieces):
            if i > 0 and overlap > 0:
                tail = pieces[i - 1][-overlap:]
                # start overlap at a word boundary
                cut = tail.find(" ")
                tail = tail[cut + 1 :] if cut != -1 else tail
                piece = f"{tail} {piece}".strip()
            meta = dict(segment.metadata)
            if len(pieces) > 1:
                meta["part"] = f"{i + 1}/{len(pieces)}"
            chunks.append(Chunk(text=piece, page_number=segment.page_number, metadata=meta))
    return chunks

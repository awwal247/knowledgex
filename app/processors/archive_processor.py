"""ZIP handling.

Archives are read in memory, never extracted to disk, never executed. Each
member must pass the same verification as a top-level upload before its content
is extracted. Members that fail are skipped and reported.
"""
from __future__ import annotations

import io
import zipfile

from ..services.document_verification_service import (
    ALLOWED_EXTENSIONS,
    extension_of,
    safe_filename,
    verify_upload,
)
from . import Segment


def extract(data: bytes, filename: str, *, config: dict, scanner, extract_member) -> tuple[list[Segment], list[dict]]:
    """Return (segments, member_reports). `extract_member(bytes, name, ext)` extracts one member."""
    segments: list[Segment] = []
    reports: list[dict] = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            member_name = safe_filename(info.filename)
            ext = extension_of(member_name)
            if ext == "zip" or ext not in ALLOWED_EXTENSIONS:
                reports.append({"name": info.filename, "status": "skipped", "reason": "Unsupported type"})
                continue
            content = zf.read(info)
            report = verify_upload(member_name, None, content, config=config, scanner=scanner)
            if not report.eligible:
                reports.append(
                    {"name": info.filename, "status": "rejected", "reason": "; ".join(report.rejection_reasons)}
                )
                continue
            try:
                for seg in extract_member(content, member_name, ext):
                    seg.metadata = {**seg.metadata, "archive": filename, "filename": f"{filename}/{member_name}"}
                    segments.append(seg)
                reports.append({"name": info.filename, "status": "ok"})
            except Exception:
                reports.append({"name": info.filename, "status": "failed", "reason": "Could not read file"})
    return segments, reports

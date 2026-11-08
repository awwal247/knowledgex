# knowledgex/app/services/conversion_service.py
"""Format conversion.

Two engines are used and the result always lists its limitations:
- Built-in: files are read into the shared block model (export_service) and
  rendered to the target format with python-docx, openpyxl, python-pptx,
  reportlab and the standard library.
- LibreOffice (headless), when installed: required for legacy and OpenDocument
  sources (DOC, PPT, XLS, ODT, ODP, ODS, RTF) and preferred for DOCX/PPTX to PDF
  because its layout fidelity is higher.

Conversion never claims perfect fidelity. Layout, fonts, images, macros,
comments and tracked changes may not survive a conversion between formats.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import export_service
from .export_service import ExportError, RenderResult

log = logging.getLogger(__name__)

LIBREOFFICE_TIMEOUT_SECONDS = 90

# source extension -> targets the built-in engine can produce
BUILTIN = {
    "docx": {"pdf", "txt", "md", "html"},
    "txt": {"docx", "pdf", "md", "html"},
    "md": {"docx", "pdf", "txt", "html"},
    "html": {"docx", "pdf", "txt", "md"},
    "pdf": {"docx", "txt", "md"},
    "pptx": {"txt", "md", "docx"},
    "xlsx": {"csv", "json", "docx", "pdf"},
    "csv": {"xlsx", "json", "docx", "pdf"},
    "json": {"csv", "xlsx", "txt"},
}

# sources that can only be converted through LibreOffice
LIBREOFFICE_ONLY = {
    "doc": {"docx", "pdf"},
    "ppt": {"pptx", "pdf"},
    "xls": {"xlsx", "csv"},
    "odt": {"docx", "pdf"},
    "odp": {"pptx", "pdf"},
    "ods": {"xlsx", "csv"},
    "rtf": {"docx", "pdf"},
}

# built-in sources whose PDF output is better when LibreOffice is available
LIBREOFFICE_PREFERRED_PDF = {"docx", "pptx"}

TARGET_FORMATS = ("docx", "pdf", "pptx", "xlsx", "csv", "json", "txt", "md", "html")

LIMITATIONS = {
    "pdf": "Converting from PDF recovers text only; layout, images and tables aren't reconstructed.",
    "docx": "Formatting such as fonts, colours, headers and footers, images and comments may not carry over.",
    "xlsx": "Formulas become their last calculated values and cell formatting is not kept.",
    "csv": "Only one table is kept and all formatting is dropped.",
    "pptx": "Slide design, images, animations and notes may not carry over.",
}


class ConversionError(RuntimeError):
    """Message is safe to show to the user."""


def libreoffice_binary() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def libreoffice_available() -> bool:
    return libreoffice_binary() is not None


def available_targets(source_ext: str) -> list[str]:
    """Targets that can really be produced on this server for the source type."""
    targets = set(BUILTIN.get(source_ext, set()))
    if libreoffice_available():
        targets |= LIBREOFFICE_ONLY.get(source_ext, set())
        if source_ext in LIBREOFFICE_PREFERRED_PDF:
            targets.add("pdf")
    return [t for t in TARGET_FORMATS if t in targets]


def via_libreoffice(data: bytes, source_ext: str, target_ext: str) -> bytes:
    """Convert with headless LibreOffice inside a throwaway directory."""
    binary = libreoffice_binary()
    if binary is None:
        raise ConversionError("This conversion needs LibreOffice, which isn't installed on this server.")
    with tempfile.TemporaryDirectory(prefix="kx-convert-") as tmp:
        root = Path(tmp)
        source = root / f"input.{source_ext}"
        output_dir = root / "out"
        output_dir.mkdir()
        source.write_bytes(data)
        command = [
            binary,
            f"-env:UserInstallation={(root / 'profile').as_uri()}",
            "--headless",
            "--norestore",
            "--convert-to",
            target_ext,
            "--outdir",
            str(output_dir),
            str(source),
        ]
        try:
            subprocess.run(
                command,
                capture_output=True,
                timeout=LIBREOFFICE_TIMEOUT_SECONDS,
                check=False,
                env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(root), "LANG": "C.UTF-8"},
            )
        except subprocess.TimeoutExpired as exc:
            raise ConversionError("The conversion took too long and was stopped.") from exc
        except OSError as exc:
            log.warning("LibreOffice could not start: %s", type(exc).__name__)
            raise ConversionError("The conversion engine couldn't be started.") from exc
        produced = output_dir / f"input.{target_ext.split(':')[0]}"
        if not produced.is_file():
            raise ConversionError("The file couldn't be converted. It may be corrupt or protected.")
        return produced.read_bytes()


def convert_legacy_office(data: bytes, ext: str) -> tuple[bytes, str]:
    """DOC -> DOCX and PPT -> PPTX so the normal extractors can read legacy files."""
    target = {"doc": "docx", "ppt": "pptx"}.get(ext)
    if target is None:
        raise ConversionError(f".{ext} files can't be converted for reading.")
    return via_libreoffice(data, ext, target), target


def convert(data: bytes, source_ext: str, target_ext: str) -> RenderResult:
    """Convert verified bytes from source_ext to target_ext and return the result with warnings."""
    source_ext, target_ext = source_ext.lower(), target_ext.lower()
    if source_ext == target_ext:
        raise ConversionError("The file is already in that format.")
    if target_ext not in available_targets(source_ext):
        if source_ext in LIBREOFFICE_ONLY and not libreoffice_available():
            raise ConversionError("Converting this file type needs LibreOffice, which isn't installed on this server.")
        raise ConversionError(f"Converting .{source_ext} to .{target_ext} isn't supported.")

    warnings: list[str] = []
    use_libreoffice = source_ext in LIBREOFFICE_ONLY or (
        target_ext == "pdf" and source_ext in LIBREOFFICE_PREFERRED_PDF and libreoffice_available()
    )
    if use_libreoffice:
        produced = via_libreoffice(data, source_ext, target_ext)
        try:
            export_service.validate_rendered(produced, target_ext)
        except ExportError as exc:
            raise ConversionError(str(exc)) from exc
        result = RenderResult(produced, target_ext, export_service.OUTPUT_MIME[target_ext])
    else:
        try:
            blocks = export_service.read_blocks(data, source_ext)
            if not blocks:
                raise ConversionError("No readable content was found to convert.")
            result = export_service.render(blocks, target_ext)
        except ExportError as exc:
            raise ConversionError(str(exc)) from exc
        warnings.extend(result.warnings)

    for key in (source_ext, target_ext):
        note = LIMITATIONS.get(key)
        if note and note not in warnings:
            warnings.append(note)
    warnings.append("Check the converted file before relying on it; conversion isn't guaranteed to be exact.")
    return RenderResult(result.data, result.ext, result.mime, warnings)

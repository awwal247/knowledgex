"""Document verification.

Nothing leaves quarantine unless every required check passes. Failures
(including an unavailable malware scanner) fail closed.
"""
from __future__ import annotations

import hashlib
import io
import mimetypes
import posixpath
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

ALLOWED_EXTENSIONS = {
    # documents
    "pdf", "docx", "doc", "odt", "rtf", "txt", "md",
    # presentations
    "pptx", "ppt", "odp",
    # spreadsheets
    "xlsx", "xls", "csv", "ods",
    # structured data
    "json", "xml", "html",
    # images
    "png", "jpg", "jpeg", "tiff",
    # archives
    "zip",
}

OOXML = {"docx", "pptx", "xlsx"}
ODF = {"odt", "odp", "ods"}
TEXT_LIKE = {"txt", "md", "csv", "json", "xml", "html", "rtf"}
MACRO_EXTENSIONS = {"docm", "xlsm", "pptm", "dotm", "xltm", "potm"}

CANONICAL_MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "doc": "application/msword",
    "xls": "application/vnd.ms-excel",
    "ppt": "application/vnd.ms-powerpoint",
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
    "rtf": "application/rtf",
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
    "json": "application/json",
    "xml": "application/xml",
    "html": "text/html",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "tiff": "image/tiff",
    "zip": "application/zip",
}

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


@dataclass
class VerificationReport:
    filename: str
    detected_format: str | None = None
    file_size: int = 0
    sha256: str | None = None
    integrity: str = "unchecked"  # ok | failed | unchecked
    malware_scan: str = "not_run"  # clean | infected | unavailable | not_run | skipped
    eligible: bool = False
    warnings: list[str] = field(default_factory=list)
    rejection_reasons: list[str] = field(default_factory=list)
    archive_entries: list[str] = field(default_factory=list)

    def reject(self, reason: str) -> None:
        self.eligible = False
        self.rejection_reasons.append(reason)

    def to_dict(self) -> dict:
        return asdict(self)


def safe_filename(name: str) -> str:
    """Strip path components and control characters from a client filename."""
    base = posixpath.basename((name or "").replace("\\", "/")).strip()
    cleaned = "".join(ch for ch in base if ch.isprintable() and ch not in '<>:"|?*')
    cleaned = cleaned.lstrip(".") or "document"
    return cleaned[:200]


def extension_of(name: str) -> str:
    return Path(name).suffix.lower().lstrip(".")


def sniff_signature(data: bytes, ext: str) -> str | None:
    """Return the format family implied by the leading bytes, or None if unknown."""
    head = data[:16]
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if head.startswith(OLE_MAGIC):
        return "ole"
    if head.startswith(b"PK\x03\x04") or head.startswith(b"PK\x05\x06"):
        return "zip"
    if head.startswith(b"{\\rtf"):
        return "rtf"
    # Text-like: no NUL bytes and decodable
    if ext in TEXT_LIKE:
        sample = data[:4096]
        if b"\x00" not in sample:
            try:
                sample.decode("utf-8")
                return "text"
            except UnicodeDecodeError:
                try:
                    sample.decode("latin-1")
                    return "text"
                except UnicodeDecodeError:
                    return None
    return None


def _signature_matches(ext: str, sig: str | None) -> bool:
    if sig is None:
        return False
    if ext == "pdf":
        return sig == "pdf"
    if ext == "png":
        return sig == "png"
    if ext in {"jpg", "jpeg"}:
        return sig == "jpg"
    if ext == "tiff":
        return sig == "tiff"
    if ext in OOXML | ODF | {"zip"}:
        return sig == "zip"
    if ext in {"doc", "xls", "ppt"}:
        return sig == "ole"
    if ext == "rtf":
        return sig in {"rtf", "text"}
    if ext in TEXT_LIKE:
        return sig == "text"
    return False


def inspect_zip_safety(
    data: bytes,
    *,
    max_entries: int,
    max_expanded_bytes: int,
    max_ratio: int,
    max_depth: int,
    depth: int = 0,
) -> tuple[list[str], list[str]]:
    """Return (entry_names, problems) for a ZIP. Never extracts to disk."""
    problems: list[str] = []
    names: list[str] = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return names, ["Archive is corrupt or not a valid ZIP file."]

    with zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            problems.append(f"Archive has too many entries ({len(infos)} > {max_entries}).")
            return names, problems

        total = 0
        for info in infos:
            name = info.filename
            names.append(name)
            norm = posixpath.normpath(name.replace("\\", "/"))
            if name.startswith(("/", "\\")) or (len(name) > 1 and name[1] == ":"):
                problems.append(f"Unsafe absolute path in archive: {name!r}.")
            if norm.startswith("../") or norm == ".." or "/../" in f"/{norm}/":
                problems.append(f"Path traversal in archive: {name!r}.")
            # Unix symlink bit lives in the high 16 bits of external_attr.
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                problems.append(f"Symbolic link in archive: {name!r}.")
            if info.flag_bits & 0x1:
                problems.append("Archive contains encrypted entries.")
            total += info.file_size
            if total > max_expanded_bytes:
                problems.append("Archive expands beyond the allowed total size.")
                break
            if info.compress_size > 0 and info.file_size / info.compress_size > max_ratio:
                problems.append(f"Suspicious compression ratio for {name!r}.")
            if extension_of(name) in {"zip"} and depth + 1 > max_depth:
                problems.append("Archive nesting is too deep.")
    return names, problems


def _check_ooxml(data: bytes, ext: str, report: VerificationReport, cfg: dict) -> None:
    names, problems = inspect_zip_safety(
        data,
        max_entries=cfg["ARCHIVE_MAX_ENTRIES"] * 20,
        max_expanded_bytes=cfg["ARCHIVE_MAX_EXPANDED_MB"] * 1024 * 1024,
        max_ratio=cfg["ARCHIVE_MAX_RATIO"],
        max_depth=cfg["ARCHIVE_MAX_DEPTH"],
    )
    for p in problems:
        report.reject(p)
    if problems:
        return
    lowered = {n.lower() for n in names}
    required = {
        "docx": "word/document.xml",
        "pptx": "ppt/presentation.xml",
        "xlsx": "xl/workbook.xml",
    }.get(ext)
    if required and required not in lowered:
        report.reject(f"File is not a valid {ext.upper()} document.")
        return
    if any(n.endswith("vbaproject.bin") for n in lowered):
        report.reject("Document contains VBA macros, which are not supported.")
    if any("/embeddings/" in n or n.startswith("embeddings/") for n in lowered):
        report.warnings.append("Document contains embedded objects; they will be ignored.")
    if "word/encryption" in " ".join(lowered) or "encryptioninfo" in " ".join(lowered):
        report.reject("Document is password protected or encrypted.")


def _check_odf(data: bytes, report: VerificationReport, cfg: dict) -> None:
    names, problems = inspect_zip_safety(
        data,
        max_entries=cfg["ARCHIVE_MAX_ENTRIES"] * 20,
        max_expanded_bytes=cfg["ARCHIVE_MAX_EXPANDED_MB"] * 1024 * 1024,
        max_ratio=cfg["ARCHIVE_MAX_RATIO"],
        max_depth=cfg["ARCHIVE_MAX_DEPTH"],
    )
    for p in problems:
        report.reject(p)
    if problems:
        return
    if "content.xml" not in {n for n in names}:
        report.reject("File is not a valid OpenDocument file.")
    if any(n.startswith("Basic/") or n.startswith("Scripts/") for n in names):
        report.reject("Document contains macros or scripts, which are not supported.")
    if "META-INF/manifest.xml" in names:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                if b"encryption-data" in zf.read("META-INF/manifest.xml"):
                    report.reject("Document is password protected or encrypted.")
        except Exception:
            report.reject("Document manifest could not be read.")


def _check_pdf(data: bytes, report: VerificationReport) -> None:
    head_tail = data[:2048] + data[-4096:]
    if b"/Encrypt" in data[-8192:] or b"/Encrypt" in data[:8192]:
        report.reject("PDF is password protected or encrypted.")
    if b"%%EOF" not in head_tail:
        report.warnings.append("PDF is missing an end-of-file marker; it may be truncated.")
    for token in (b"/JavaScript", b"/JS ", b"/Launch", b"/EmbeddedFile"):
        if token in data:
            report.warnings.append(
                f"PDF contains {token.decode().strip('/ ').lower()} content; it will be ignored."
            )


def _check_image(data: bytes, report: VerificationReport) -> None:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as img:
            img.verify()
        with Image.open(io.BytesIO(data)) as img:
            if img.width * img.height > 100_000_000:
                report.reject("Image dimensions are too large.")
    except Exception:
        report.reject("Image is corrupt or unreadable.")


def _check_legacy_ole(data: bytes, report: VerificationReport) -> None:
    # Legacy binary Office files may carry macros; reject when VBA streams are present.
    if b"_VBA_PROJECT" in data or b"VBA/" in data or b"Macros" in data[:200_000]:
        report.reject("Legacy Office file appears to contain macros, which are not supported.")
    if b"EncryptedPackage" in data or b"StrongEncryptionDataSpace" in data:
        report.reject("Document is password protected or encrypted.")


def verify_upload(
    filename: str,
    declared_mime: str | None,
    data: bytes,
    *,
    config: dict,
    scanner=None,
) -> VerificationReport:
    """Run the mandatory verification steps and return a report.

    `scanner` is an object with `.scan(bytes) -> ("clean"|"infected"|"unavailable", detail)`.
    """
    name = safe_filename(filename)
    ext = extension_of(name)
    report = VerificationReport(filename=name, file_size=len(data))
    report.sha256 = hashlib.sha256(data).hexdigest()

    # 1. Size
    max_bytes = config["MAX_UPLOAD_MB"] * 1024 * 1024
    if not data:
        report.reject("File is empty.")
        return report
    if len(data) > max_bytes:
        report.reject(f"File is larger than {config['MAX_UPLOAD_MB']} MB.")
        return report

    # 2. Extension allowlist
    if ext in MACRO_EXTENSIONS:
        report.reject("Macro-enabled Office files are not supported.")
        return report
    if ext not in ALLOWED_EXTENSIONS:
        report.reject(f"File type .{ext or '?'} is not supported.")
        return report
    report.detected_format = ext

    # 3. Declared MIME vs extension, and real signature
    if declared_mime and declared_mime != "application/octet-stream":
        guessed = mimetypes.guess_type(name)[0]
        canonical = CANONICAL_MIME.get(ext)
        base_declared = declared_mime.split(";")[0].strip().lower()
        known = {canonical, guessed}
        text_ok = ext in TEXT_LIKE and base_declared.startswith(("text/", "application/json", "application/xml"))
        zip_ok = ext in OOXML | ODF and base_declared in {"application/zip", "application/x-zip-compressed"}
        if base_declared not in known and not text_ok and not zip_ok:
            report.warnings.append(
                f"Declared type {base_declared} differs from the .{ext} extension."
            )
    sig = sniff_signature(data, ext)
    if not _signature_matches(ext, sig):
        report.reject("File contents don't match the .{} extension.".format(ext))
        return report

    # 4. Integrity, encryption, macros, archives
    if ext == "pdf":
        _check_pdf(data, report)
    elif ext in OOXML:
        _check_ooxml(data, ext, report, config)
    elif ext in ODF:
        _check_odf(data, report, config)
    elif ext in {"doc", "xls", "ppt"}:
        _check_legacy_ole(data, report)
    elif ext in {"png", "jpg", "jpeg", "tiff"}:
        _check_image(data, report)
    elif ext == "zip":
        names, problems = inspect_zip_safety(
            data,
            max_entries=config["ARCHIVE_MAX_ENTRIES"],
            max_expanded_bytes=config["ARCHIVE_MAX_EXPANDED_MB"] * 1024 * 1024,
            max_ratio=config["ARCHIVE_MAX_RATIO"],
            max_depth=config["ARCHIVE_MAX_DEPTH"],
        )
        report.archive_entries = [n for n in names][:50]
        for p in problems:
            report.reject(p)
    elif ext == "html":
        if b"<script" in data[:2_000_000].lower():
            report.warnings.append("HTML contains scripts; they will be ignored, never executed.")

    report.integrity = "failed" if report.rejection_reasons else "ok"

    # 5. Malware scan: fail closed when required
    if report.rejection_reasons:
        report.malware_scan = "not_run"
    elif scanner is None:
        if config.get("SCAN_REQUIRED"):
            report.malware_scan = "unavailable"
            report.reject("Malware scanning is unavailable, so the file can't be accepted.")
        else:
            report.malware_scan = "skipped"
            report.warnings.append("Malware scanning is disabled in this environment.")
    else:
        status, detail = scanner.scan(data)
        report.malware_scan = status
        if status == "infected":
            report.reject("Malware was detected in this file.")
        elif status != "clean":
            if config.get("SCAN_REQUIRED"):
                report.reject("Malware scanning failed, so the file can't be accepted.")
            else:
                report.warnings.append("Malware scan could not complete.")

    # 6. Eligibility
    report.eligible = not report.rejection_reasons
    return report

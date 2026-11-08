# knowledgex/app/services/ingestion_service.py
"""Document ingestion pipeline (spec section 9 order).

Runs synchronously inside the upload request. For large workloads move
`ingest_upload` into a background worker; it only needs the raw bytes.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from flask import current_app

from ..extensions import db
from ..models import Document
from . import chunking_service, vector_store
from .auth_service import audit
from .conversion_service import ConversionError
from .document_verification_service import (
    CANONICAL_MIME,
    extension_of,
    safe_filename,
    verify_upload,
)
from .embedding_service import EmbeddingError, get_embedder
from .extraction_service import ExtractionError, extract_document
from .guardrail_service import detect_injection
from .malware_scan_service import get_scanner
from .storage_service import StorageError, build_object_path, get_storage

log = logging.getLogger(__name__)


def _set_status(doc: Document, status: str, detail: str | None = None) -> None:
    doc.processing_status = status
    doc.status_detail = (detail or "")[:255] or None
    db.session.commit()


def ingest_upload(user, filename: str, declared_mime: str | None, data: bytes) -> Document:
    """Verify, store, extract and index one upload. Returns the Document in its final state."""
    cfg = current_app.config
    name = safe_filename(filename)
    ext = extension_of(name)

    doc = Document(
        user_id=user.id,
        filename=name,
        file_type=ext or "unknown",
        file_size=len(data),
        processing_status="verifying",
    )
    db.session.add(doc)
    db.session.commit()

    # Steps 2-6: verification (fails closed)
    report = verify_upload(name, declared_mime, data, config=cfg, scanner=get_scanner(cfg))
    doc.verification_report = report.to_dict()
    doc.checksum_sha256 = report.sha256
    doc.detected_mime = CANONICAL_MIME.get(ext)
    if not report.eligible:
        audit("upload_rejected", user_id=user.id, resource_type="document", resource_id=doc.public_id)
        _set_status(doc, "rejected", "; ".join(report.rejection_reasons))
        return doc
    _set_status(doc, "verified")

    # Step 7: private storage, only after verification
    try:
        storage = get_storage(cfg)
        path = build_object_path(user.public_id, doc.public_id, "original", name)
        storage.upload(path, data, doc.detected_mime or "application/octet-stream")
        doc.storage_path = path
    except StorageError:
        log.exception("Storage failed for document %s", doc.public_id)
        _set_status(doc, "failed", "Couldn't save the file. Try again.")
        return doc
    _set_status(doc, "processing")

    # Steps 8-11: extract, chunk, embed, index
    try:
        segments, member_reports = extract_document(
            data, name, ext, doc.verification_report, config=cfg, scanner=get_scanner(cfg)
        )
        if member_reports:
            doc.verification_report = {**doc.verification_report, "archive_members": member_reports}
        if not segments:
            _set_status(doc, "failed", "No readable text was found in this file.")
            return doc

        chunks = chunking_service.chunk_segments(
            segments, cfg["CHUNK_SIZE_CHARS"], cfg["CHUNK_OVERLAP_CHARS"]
        )
        flags = [bool(detect_injection(c.text)) for c in chunks]
        vectors = get_embedder(cfg).embed([c.text for c in chunks])

        vector_store.add_chunks(doc, chunks, vectors, flags)
        doc.processing_status = "indexed"
        doc.status_detail = (
            f"{sum(flags)} passage(s) contained instruction-like text and are handled as untrusted data."
            if any(flags)
            else None
        )
        doc.indexed_at = datetime.now(timezone.utc)
        audit("document_indexed", user_id=user.id, resource_type="document", resource_id=doc.public_id)
        db.session.commit()
    except (ExtractionError, EmbeddingError, RuntimeError, ValueError) as exc:
        db.session.rollback()
        log.warning("Processing failed for %s: %s", doc.public_id, type(exc).__name__)
        doc = db.session.get(Document, doc.id)
        _set_status(doc, "failed", _public_reason(exc))
    except Exception:
        db.session.rollback()
        log.exception("Unexpected processing error for %s", doc.public_id)
        doc = db.session.get(Document, doc.id)
        _set_status(doc, "failed", "Processing failed. Try uploading again.")
    return doc


def _public_reason(exc: Exception) -> str:
    if isinstance(exc, ConversionError):
        return str(exc)
    if isinstance(exc, EmbeddingError):
        return "The embedding service is unavailable. Try again shortly."
    if isinstance(exc, ExtractionError):
        return "This file type couldn't be read."
    if isinstance(exc, ValueError):
        return "The file couldn't be read. It may be corrupt or protected."
    return "Processing failed. Try uploading again."


def delete_document(doc: Document) -> None:
    """Remove vectors, stored objects (original and versions) and the database rows.

    Storage is cleaned first so a storage failure aborts before orphaning objects.
    """
    storage = get_storage(current_app.config)
    owner_public_id = doc.owner.public_id
    storage.delete_prefix(f"{owner_public_id}/{doc.public_id}")
    vector_store.delete_document_vectors(doc.id, doc.user_id)
    audit("document_deleted", user_id=doc.user_id, resource_type="document", resource_id=doc.public_id)
    db.session.delete(doc)
    db.session.commit()

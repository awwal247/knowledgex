# knowledgex/app/blueprints/conversion/__init__.py
import io
import json
from pathlib import Path
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, render_template, request, send_file
from flask_login import current_user, login_required

from ...extensions import db, limiter
from ...models import Document
from ...services import conversion_service, editing_service, export_service, guardrail_service, openrouter_service
from ...services import retrieval_service
from ...services.auth_service import audit
from ...services.authz import get_owned_document, get_owned_version
from ...services.storage_service import StorageError, get_storage

bp = Blueprint("conversion", __name__)

WARNINGS_HEADER = "X-Conversion-Warnings"


def _error(message: str, status: int = 400):
    return jsonify(error={"code": status, "message": message}), status


def _file_response(result: export_service.RenderResult, stem: str):
    response = send_file(
        io.BytesIO(result.data),
        mimetype=result.mime,
        as_attachment=True,
        download_name=f"{Path(stem).stem or 'document'}.{result.ext}",
    )
    # URL-quoted JSON so non-ASCII text can't break the header; the browser decodes it.
    response.headers[WARNINGS_HEADER] = quote(json.dumps(result.warnings))
    response.headers["Access-Control-Expose-Headers"] = WARNINGS_HEADER
    response.headers["Cache-Control"] = "no-store"
    return response


def _source_bytes(document: Document, which: str) -> bytes:
    storage = get_storage(current_app.config)
    try:
        if which == "original":
            if not document.storage_path:
                raise StorageError("missing")
            return storage.download(document.storage_path)
        if which == "current":
            return editing_service.current_bytes(document, current_app.config)
        version = get_owned_version(document, which)
        if version.state != "accepted":
            raise StorageError("not accepted")
        return storage.download(version.storage_path)
    except (StorageError, editing_service.EditingError) as exc:
        raise LookupError("That version isn't available.") from exc


@bp.get("/convert")
@login_required
def convert_home():
    documents = (
        Document.query.filter_by(user_id=current_user.id, processing_status="indexed")
        .order_by(Document.updated_at.desc())
        .all()
    )
    targets = {d.public_id: conversion_service.available_targets(d.file_type) for d in documents}
    return render_template(
        "conversion/index.html",
        documents=documents,
        targets=targets,
        libreoffice=conversion_service.libreoffice_available(),
        formats=conversion_service.TARGET_FORMATS,
    )


@bp.get("/api/documents/<doc_id>/export/formats")
@login_required
def export_formats(doc_id):
    document = get_owned_document(doc_id)
    same = [document.file_type] if document.file_type in conversion_service.TARGET_FORMATS else []
    return jsonify(formats=same + conversion_service.available_targets(document.file_type))


@bp.post("/api/documents/<doc_id>/export")
@login_required
@limiter.limit("60 per hour")
def export_document(doc_id):
    document = get_owned_document(doc_id)
    if document.processing_status != "indexed":
        return _error("This document hasn't finished processing.")
    body = request.get_json(silent=True) or {}
    target = str(body.get("format") or "").lower()
    which = str(body.get("version") or "current")
    if target not in conversion_service.TARGET_FORMATS:
        return _error("Choose a supported format.")
    try:
        data = _source_bytes(document, which)
    except LookupError as exc:
        return _error(str(exc), 404)

    if target == document.file_type:
        # Same format: return the authorised copy as it is, no conversion.
        result = export_service.RenderResult(data, target, export_service.OUTPUT_MIME.get(target, "application/octet-stream"))
    else:
        try:
            result = conversion_service.convert(data, document.file_type, target)
        except conversion_service.ConversionError as exc:
            return _error(str(exc))
    audit("document_exported", user_id=current_user.id, resource_type="document", resource_id=document.public_id, detail=target)
    db.session.commit()
    return _file_response(result, document.filename)


@bp.post("/api/generate/from-spec")
@login_required
@limiter.limit("60 per hour")
def generate_from_spec():
    body = request.get_json(silent=True) or {}
    fmt = str(body.get("format") or "").lower()
    if fmt not in export_service.RENDERERS:
        return _error("Choose a supported format.")
    try:
        result = export_service.generate_from_spec(body.get("spec"), fmt)
    except export_service.ExportError as exc:
        return _error(str(exc))
    return _file_response(result, str((body.get("spec") or {}).get("title") or "document"))


@bp.post("/api/generate")
@login_required
@limiter.limit("20 per hour")
def generate_with_ai():
    body = request.get_json(silent=True) or {}
    prompt = (body.get("prompt") or "").strip() if isinstance(body.get("prompt"), str) else ""
    ok, message = guardrail_service.validate_user_query(prompt)
    if not ok:
        return _error(message)
    fmt = str(body.get("format") or "").lower()
    if fmt not in export_service.RENDERERS:
        return _error("Choose a supported format.")
    ids = body.get("document_ids")
    if ids is not None and not (isinstance(ids, list) and all(isinstance(i, str) for i in ids) and len(ids) <= 5):
        return _error("document_ids must be a list of up to 5 ids.")
    documents = retrieval_service.resolve_documents(current_user.id, ids) if ids else []
    if ids and len(documents) != len(set(ids)):
        return _error("One or more selected documents aren't available or haven't finished processing.")
    model = openrouter_service.resolve_model(current_app.config, body.get("model") or None)
    if not model:
        return _error("No AI model is available. Choose a model and try again.", 503)

    context = "(no reference documents were selected)"
    if documents:
        try:
            passages = retrieval_service.retrieve(current_user.id, prompt, documents)
        except Exception:
            current_app.logger.exception("Retrieval failed during generation")
            return _error("Couldn't search your documents. Try again.", 502)
        context = "\n\n".join(
            guardrail_service.fence_untrusted(f"DOCUMENT {p['filename']}", p["text"]) for p in passages
        ) or "(no relevant passages were found)"
    messages = [
        {"role": "system", "content": export_service.GENERATION_SYSTEM_PROMPT},
        {"role": "user", "content": f"Reference passages:\n{context}\n\nRequest: {prompt}"},
    ]
    try:
        raw = openrouter_service.complete(current_app.config, model, messages, max_tokens=3500, json_mode=True)
        result = export_service.generate_from_spec(export_service.parse_model_json(raw), fmt)
    except (openrouter_service.OpenRouterError, export_service.ExportError) as exc:
        return _error(str(exc), 502 if isinstance(exc, openrouter_service.OpenRouterError) else 400)
    result.warnings.append("AI-generated content can contain mistakes. Review it before using it.")
    audit("document_generated", user_id=current_user.id, detail=fmt)
    db.session.commit()
    return _file_response(result, "generated-document")

# knowledgex/app/blueprints/api/__init__.py
import io

from flask import Blueprint, abort, current_app, jsonify, request, send_file
from flask_login import current_user, login_required

from ...extensions import db, limiter
from ...models import Document, DocumentChunk
from ...services import ingestion_service, openrouter_service
from ...services.authz import get_owned_document
from ...services.storage_service import StorageError, get_storage

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.get("/documents")
@login_required
def list_documents():
    docs = (
        Document.query.filter_by(user_id=current_user.id).order_by(Document.created_at.desc()).limit(200).all()
    )
    return jsonify(documents=[d.to_dict() for d in docs])


@bp.post("/documents")
@login_required
@limiter.limit("30 per hour")
def upload_documents():
    files = request.files.getlist("files")
    if not files:
        return jsonify(error={"code": 400, "message": "Choose at least one file to upload."}), 400
    if len(files) > 10:
        return jsonify(error={"code": 400, "message": "Upload up to 10 files at a time."}), 400
    results = []
    for storage_file in files:
        data = storage_file.read(current_app.config["MAX_CONTENT_LENGTH"] + 1)
        doc = ingestion_service.ingest_upload(
            current_user, storage_file.filename or "document", storage_file.mimetype, data
        )
        entry = doc.to_dict()
        entry["verification"] = _public_report(doc)
        results.append(entry)
    return jsonify(documents=results), 201


def _public_report(doc: Document) -> dict:
    """Verification report fields the owner may see. Hash and internals are omitted."""
    report = doc.verification_report or {}
    return {
        "filename": report.get("filename"),
        "detected_format": report.get("detected_format"),
        "file_size": report.get("file_size"),
        "integrity": report.get("integrity"),
        "malware_scan": report.get("malware_scan"),
        "eligible": report.get("eligible"),
        "warnings": report.get("warnings", []),
        "rejection_reasons": report.get("rejection_reasons", []),
        "archive_members": report.get("archive_members", []),
    }


@bp.get("/documents/<doc_id>")
@login_required
def document_detail(doc_id):
    doc = get_owned_document(doc_id)
    data = doc.to_dict()
    data["chunk_count"] = doc.chunks.count()
    return jsonify(document=data)


@bp.get("/documents/<doc_id>/verification")
@login_required
def document_verification(doc_id):
    doc = get_owned_document(doc_id)
    return jsonify(verification=_public_report(doc))


@bp.get("/documents/<doc_id>/preview")
@login_required
def document_preview(doc_id):
    """First indexed passages, so the workspace can show what was read. Owner only."""
    doc = get_owned_document(doc_id)
    chunks = doc.chunks.order_by(DocumentChunk.id).limit(6).all()
    return jsonify(
        passages=[
            {"page_number": c.page_number, "text": c.chunk_text[:1200]} for c in chunks
        ],
        total=doc.chunks.count(),
    )


@bp.patch("/documents/<doc_id>/favorite")
@login_required
def set_favorite(doc_id):
    doc = get_owned_document(doc_id)
    body = request.get_json(silent=True) or {}
    value = body.get("is_favorite")
    if not isinstance(value, bool):
        return jsonify(error={"code": 400, "message": "is_favorite must be true or false."}), 400
    doc.is_favorite = value
    db.session.commit()
    return jsonify(document=doc.to_dict())


@bp.delete("/documents/<doc_id>")
@login_required
def delete_document(doc_id):
    doc = get_owned_document(doc_id)
    try:
        ingestion_service.delete_document(doc)
    except StorageError:
        db.session.rollback()
        return jsonify(error={"code": 502, "message": "Couldn't remove the stored file. Try again."}), 502
    return jsonify(deleted=True)


@bp.get("/documents/<doc_id>/original")
@login_required
def download_original(doc_id):
    doc = get_owned_document(doc_id)
    if not doc.storage_path:
        abort(404)
    storage = get_storage(current_app.config)
    try:
        url = storage.signed_url(doc.storage_path, expires_in=120)
        if url:
            return jsonify(url=url, expires_in=120)
        data = storage.download(doc.storage_path)
    except StorageError:
        abort(404)
    return send_file(
        io.BytesIO(data),
        as_attachment=True,
        download_name=doc.filename,
        mimetype=doc.detected_mime or "application/octet-stream",
    )


@bp.get("/models")
@login_required
def models():
    free_only = request.args.get("free") == "1"
    try:
        items = openrouter_service.list_models(current_app.config, free_only=free_only)
    except openrouter_service.OpenRouterError as exc:
        return jsonify(error={"code": 502, "message": str(exc)}), 502
    query = (request.args.get("q") or "").lower()
    if query:
        items = [m for m in items if query in m["id"].lower() or query in (m["name"] or "").lower()]
    return jsonify(models=items[:200])

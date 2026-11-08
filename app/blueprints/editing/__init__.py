# knowledgex/app/blueprints/editing/__init__.py
from flask import Blueprint, current_app, jsonify, render_template, request
from flask_login import current_user, login_required

from ...extensions import limiter
from ...models import Document, DocumentVersion
from ...services import editing_ops, editing_service, openrouter_service
from ...services.authz import get_owned_document, get_owned_version

bp = Blueprint("editing", __name__)


def _error(message: str, status: int = 400):
    return jsonify(error={"code": status, "message": message}), status


def _version_payload(version: DocumentVersion, *, with_changes: bool = False) -> dict:
    data = version.to_dict()
    if with_changes:
        data["changes"] = version.diff_preview or []
    return data


@bp.get("/editing")
@login_required
def editing_home():
    documents = (
        Document.query.filter(
            Document.user_id == current_user.id,
            Document.processing_status == "indexed",
            Document.file_type.in_(sorted(editing_ops.EDITABLE)),
        )
        .order_by(Document.updated_at.desc())
        .all()
    )
    return render_template("editing/index.html", documents=documents)


@bp.get("/api/documents/<doc_id>/versions")
@login_required
def list_versions(doc_id):
    document = get_owned_document(doc_id)
    versions = [v for v in document.versions.all() if v.state != "rejected"]
    current = editing_service.current_version(document)
    return jsonify(
        versions=[_version_payload(v, with_changes=v.state == "candidate") for v in versions],
        current=current.public_id if current else "original",
    )


@bp.get("/api/documents/<doc_id>/edit-proposals")
@login_required
def list_proposals(doc_id):
    document = get_owned_document(doc_id)
    pending = document.versions.filter_by(state="candidate").all()
    return jsonify(proposals=[_version_payload(v, with_changes=True) for v in pending])


@bp.post("/api/documents/<doc_id>/edit-proposals")
@login_required
@limiter.limit("30 per hour")
def create_proposal(doc_id):
    document = get_owned_document(doc_id)
    body = request.get_json(silent=True) or {}
    instruction = body.get("instruction")
    if not isinstance(instruction, str):
        return _error("Describe the change you want.")
    model = openrouter_service.resolve_model(current_app.config, body.get("model") or None)
    if not model:
        return _error("No AI model is available. Choose a model and try again.", 503)
    try:
        version = editing_service.propose_edit(current_user, document, instruction.strip(), current_app.config, model)
    except editing_service.EditingError as exc:
        return _error(str(exc))
    return jsonify(proposal=_version_payload(version, with_changes=True)), 201


@bp.post("/api/documents/<doc_id>/edit-proposals/<version_id>/accept")
@login_required
def accept_proposal(doc_id, version_id):
    document = get_owned_document(doc_id)
    version = get_owned_version(document, version_id)
    try:
        accepted = editing_service.accept_version(current_user, document, version, current_app.config)
    except editing_service.EditingError as exc:
        return _error(str(exc))
    return jsonify(version=_version_payload(accepted))


@bp.post("/api/documents/<doc_id>/edit-proposals/<version_id>/reject")
@login_required
def reject_proposal(doc_id, version_id):
    document = get_owned_document(doc_id)
    version = get_owned_version(document, version_id)
    try:
        editing_service.reject_version(current_user, document, version, current_app.config)
    except editing_service.EditingError as exc:
        return _error(str(exc))
    return jsonify(rejected=True)


@bp.post("/api/documents/<doc_id>/versions/original/restore")
@login_required
def restore_original(doc_id):
    document = get_owned_document(doc_id)
    try:
        version = editing_service.restore_original(current_user, document, current_app.config)
    except editing_service.EditingError as exc:
        return _error(str(exc))
    return jsonify(version=_version_payload(version)), 201


@bp.post("/api/documents/<doc_id>/versions/<version_id>/restore")
@login_required
def restore_version(doc_id, version_id):
    document = get_owned_document(doc_id)
    version = get_owned_version(document, version_id)
    try:
        restored = editing_service.restore_version(current_user, document, version, current_app.config)
    except editing_service.EditingError as exc:
        return _error(str(exc))
    return jsonify(version=_version_payload(restored)), 201


@bp.delete("/api/documents/<doc_id>/versions/<version_id>")
@login_required
def delete_version(doc_id, version_id):
    document = get_owned_document(doc_id)
    version = get_owned_version(document, version_id)
    try:
        editing_service.delete_version(current_user, document, version, current_app.config)
    except editing_service.EditingError as exc:
        return _error(str(exc), 502)
    return jsonify(deleted=True)

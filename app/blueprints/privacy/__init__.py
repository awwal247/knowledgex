# knowledgex/app/blueprints/privacy/__init__.py
import json

from flask import Blueprint, Response, current_app, jsonify, request, session
from flask_login import current_user, login_required, logout_user

from ...extensions import db, limiter
from ...models import ConsentRecord, Conversation, Document
from ...services import privacy_service
from ...services.auth_service import audit

bp = Blueprint("privacy", __name__)


def _error(message: str, status: int = 400):
    return jsonify(error={"code": status, "message": message}), status


@bp.get("/api/settings/privacy")
@login_required
def privacy_overview():
    latest = current_user.consents.order_by(ConsentRecord.accepted_at.desc()).first()
    return jsonify(
        documents=Document.query.filter_by(user_id=current_user.id).count(),
        conversations=Conversation.query.filter_by(user_id=current_user.id).count(),
        consent={
            "privacy_version": latest.privacy_version,
            "terms_version": latest.terms_version,
            "accepted_at": latest.accepted_at.isoformat(),
        }
        if latest
        else None,
        retention="Documents, versions and conversations are kept until you delete them.",
        deletion_requested=current_user.deletion_requested_at is not None,
    )


@bp.get("/api/settings/privacy/export")
@login_required
@limiter.limit("5 per hour")
def export_data():
    payload = privacy_service.export_personal_data(current_user)
    audit("personal_data_exported", user_id=current_user.id)
    db.session.commit()
    response = Response(json.dumps(payload, indent=2, ensure_ascii=False), mimetype="application/json")
    response.headers["Content-Disposition"] = 'attachment; filename="knowledgex-data-export.json"'
    return response


@bp.post("/api/settings/privacy/delete-conversations")
@login_required
@limiter.limit("10 per hour")
def delete_conversations():
    count = privacy_service.delete_all_conversations(current_user)
    return jsonify(deleted=count)


@bp.post("/api/settings/privacy/delete-account")
@login_required
@limiter.limit("3 per hour")
def delete_account():
    body = request.get_json(silent=True) or {}
    if body.get("confirm") != "DELETE":
        return _error("Type DELETE to confirm account deletion.")
    password = body.get("password")
    if not isinstance(password, str) or not current_user.check_password(password):
        return _error("Your password is incorrect.", 403)
    user = current_user._get_current_object()
    privacy_service.request_account_deletion(user)
    logout_user()
    session.clear()
    try:
        privacy_service.purge_user(user, current_app.config)
    except privacy_service.PrivacyError:
        db.session.rollback()
        # The account is already flagged and signed out; the retry job finishes the removal.
        return jsonify(deleted=False, pending=True, message="Your account is closed. Remaining files are being removed."), 202
    return jsonify(deleted=True)

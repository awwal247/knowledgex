# knowledgex/app/blueprints/settings/__init__.py
from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user, login_required

from ...extensions import db
from ...models import ConsentRecord, Conversation, Document

bp = Blueprint("settings", __name__)

THEMES = ("light", "dark")


@bp.get("/settings")
@login_required
def index():
    latest = current_user.consents.order_by(ConsentRecord.accepted_at.desc()).first()
    documents = Document.query.filter_by(user_id=current_user.id).order_by(Document.created_at.desc()).all()
    conversation_count = Conversation.query.filter_by(user_id=current_user.id).count()
    return render_template(
        "settings/index.html",
        consent=latest,
        documents=documents,
        conversation_count=conversation_count,
    )


@bp.patch("/api/settings/theme")
@login_required
def set_theme():
    body = request.get_json(silent=True) or {}
    theme = body.get("theme")
    if theme not in THEMES:
        return jsonify(error={"code": 400, "message": "Theme must be light or dark."}), 400
    current_user.theme = theme
    db.session.commit()
    return jsonify(theme=theme)

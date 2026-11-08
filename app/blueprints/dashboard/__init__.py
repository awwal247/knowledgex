# knowledgex/app/blueprints/dashboard/__init__.py
from flask import Blueprint, redirect, render_template, url_for
from flask_login import current_user, login_required
from sqlalchemy import func

from ...extensions import db
from ...models import AuditEvent, Document

bp = Blueprint("dashboard", __name__)

# Audit events that make sense to show a person as "recent activity".
ACTIVITY_LABELS = {
    "document_indexed": "Document processed",
    "upload_rejected": "Upload rejected",
    "document_deleted": "Document deleted",
    "edit_proposed": "Edit proposed",
    "edit_accepted": "Edit accepted",
    "edit_rejected": "Edit rejected",
    "version_restored": "Version restored",
    "document_exported": "File exported",
    "conversation_deleted": "Conversation deleted",
    "login": "Signed in",
}


@bp.get("/")
def home():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    return redirect(url_for("auth.login"))


@bp.get("/dashboard")
@login_required
def index():
    recent = (
        Document.query.filter_by(user_id=current_user.id).order_by(Document.created_at.desc()).limit(6).all()
    )
    counts = dict(
        db.session.query(Document.processing_status, func.count(Document.id))
        .filter(Document.user_id == current_user.id)
        .group_by(Document.processing_status)
        .all()
    )
    events = (
        AuditEvent.query.filter(
            AuditEvent.user_id == current_user.id, AuditEvent.event_type.in_(list(ACTIVITY_LABELS))
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(8)
        .all()
    )
    activity = [{"label": ACTIVITY_LABELS[e.event_type], "at": e.created_at} for e in events]
    favorites = (
        Document.query.filter_by(user_id=current_user.id, is_favorite=True)
        .order_by(Document.updated_at.desc())
        .limit(6)
        .all()
    )
    return render_template(
        "dashboard/index.html",
        recent=recent,
        favorites=favorites,
        counts=counts,
        total=sum(counts.values()),
        activity=activity,
    )

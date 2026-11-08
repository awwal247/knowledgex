# knowledgex/app/blueprints/documents/__init__.py
from flask import Blueprint, render_template, request
from flask_login import current_user, login_required

from ...models import Document
from ...services.authz import get_owned_document
from ...services.editing_ops import EDITABLE

bp = Blueprint("documents", __name__)


@bp.get("/documents")
@login_required
def list_documents():
    status = request.args.get("status")
    query = Document.query.filter_by(user_id=current_user.id)
    if status:
        query = query.filter_by(processing_status=status)
    docs = query.order_by(Document.created_at.desc()).all()
    return render_template("documents/list.html", documents=docs, active_status=status)


@bp.get("/documents/<doc_id>")
@login_required
def workspace(doc_id):
    doc = get_owned_document(doc_id)
    versions = [v.to_dict() for v in doc.versions.all() if v.state != "rejected"]
    return render_template(
        "documents/workspace.html",
        document=doc,
        versions=versions,
        editable=doc.file_type in EDITABLE,
    )

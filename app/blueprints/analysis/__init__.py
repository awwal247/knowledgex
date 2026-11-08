from flask import Blueprint, current_app, jsonify, render_template, request
from flask_login import current_user, login_required

from ...extensions import limiter
from ...models import Document
from ...services import analysis_service, openrouter_service
from ...services.authz import get_owned_document

bp = Blueprint("analysis", __name__)

LOCAL_TASKS = {"keywords", "numeric"}


def _error(message: str, status: int = 400):
    return jsonify(error={"code": status, "message": message}), status


def _model_for(body: dict) -> str | None:
    cfg = current_app.config
    requested = body.get("model")
    if requested:
        return requested if openrouter_service.is_known_model(cfg, requested) else None
    try:
        free = openrouter_service.list_models(cfg, free_only=True)
    except openrouter_service.OpenRouterError:
        return None
    return free[0]["id"] if free else None


@bp.get("/analysis")
@login_required
def analysis_home():
    docs = Document.query.filter_by(user_id=current_user.id, processing_status="indexed").all()
    return render_template(
        "analysis/index.html",
        documents=docs,
        tasks=sorted(analysis_service.LLM_TASKS) + sorted(LOCAL_TASKS),
    )


@bp.post("/api/documents/<doc_id>/analysis")
@login_required
@limiter.limit("30 per hour")
def run_analysis(doc_id):
    doc = get_owned_document(doc_id)
    body = request.get_json(silent=True) or {}
    task = body.get("task")
    if not isinstance(task, str):
        return _error("Choose an analysis type.")
    model = None
    if task not in LOCAL_TASKS:
        model = _model_for(body)
        if not model:
            return _error("No AI model is available. Choose a model and try again.", 503)
    try:
        result = analysis_service.run_analysis(
            doc, task, current_app.config, model or "", focus=str(body.get("focus") or "")[:500]
        )
    except analysis_service.AnalysisError as exc:
        return _error(str(exc))
    return jsonify(result)


@bp.post("/api/analysis/compare")
@login_required
@limiter.limit("15 per hour")
def compare():
    body = request.get_json(silent=True) or {}
    ids = body.get("document_ids")
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or not 2 <= len(ids) <= 5:
        return _error("Select between 2 and 5 documents to compare.")
    docs = [get_owned_document(i) for i in dict.fromkeys(ids)]  # 404 if any isn't the user's
    model = _model_for(body)
    if not model:
        return _error("No AI model is available. Choose a model and try again.", 503)
    try:
        result = analysis_service.compare_documents(
            docs, current_app.config, model, focus=str(body.get("focus") or "")[:500]
        )
    except analysis_service.AnalysisError as exc:
        return _error(str(exc))
    return jsonify(result)

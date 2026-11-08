import json

from flask import Blueprint, Response, current_app, jsonify, render_template, request, stream_with_context
from flask_login import current_user, login_required

from ...extensions import db, limiter
from ...models import Conversation, Document, Message
from ...services import exa_service, guardrail_service, openrouter_service, retrieval_service
from ...services.auth_service import audit
from ...services.authz import get_owned_conversation, get_owned_document

bp = Blueprint("chat", __name__)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _error(message: str, status: int = 400):
    return jsonify(error={"code": status, "message": message}), status


@bp.get("/chat")
@login_required
def chat_home():
    conversations = (
        Conversation.query.filter_by(user_id=current_user.id).order_by(Conversation.updated_at.desc()).limit(50).all()
    )
    documents = Document.query.filter_by(user_id=current_user.id, processing_status="indexed").all()
    return render_template("chat/index.html", conversations=conversations, documents=documents)


@bp.get("/chat/<conversation_id>")
@login_required
def chat_conversation(conversation_id):
    convo = get_owned_conversation(conversation_id)
    documents = Document.query.filter_by(user_id=current_user.id, processing_status="indexed").all()
    conversations = (
        Conversation.query.filter_by(user_id=current_user.id).order_by(Conversation.updated_at.desc()).limit(50).all()
    )
    return render_template(
        "chat/index.html", conversations=conversations, documents=documents, active=convo
    )


# ---- JSON API ---------------------------------------------------------------

@bp.get("/api/conversations")
@login_required
def list_conversations():
    items = (
        Conversation.query.filter_by(user_id=current_user.id).order_by(Conversation.updated_at.desc()).limit(100).all()
    )
    return jsonify(conversations=[c.to_dict() for c in items])


@bp.get("/api/conversations/<conversation_id>/messages")
@login_required
def conversation_messages(conversation_id):
    convo = get_owned_conversation(conversation_id)
    return jsonify(conversation=convo.to_dict(), messages=[m.to_dict() for m in convo.messages.all()])


@bp.delete("/api/conversations/<conversation_id>")
@login_required
def delete_conversation(conversation_id):
    convo = get_owned_conversation(conversation_id)
    audit("conversation_deleted", user_id=current_user.id, resource_type="conversation", resource_id=convo.public_id)
    db.session.delete(convo)
    db.session.commit()
    return jsonify(deleted=True)


def _pick_model(requested: str | None, convo: Conversation | None) -> str | None:
    cfg = current_app.config
    model = requested or (convo.model_id if convo else None)
    if model:
        return model if openrouter_service.is_known_model(cfg, model) else None
    try:
        free = openrouter_service.list_models(cfg, free_only=True)
    except openrouter_service.OpenRouterError:
        return None
    return free[0]["id"] if free else None


@bp.post("/api/chat/stream")
@login_required
@limiter.limit("60 per hour")
def chat_stream():
    return _handle_chat(request.get_json(silent=True) or {}, forced_doc_id=None)


@bp.post("/api/documents/<doc_id>/chat")
@login_required
@limiter.limit("60 per hour")
def document_chat(doc_id):
    get_owned_document(doc_id)  # 404 for anyone but the owner
    return _handle_chat(request.get_json(silent=True) or {}, forced_doc_id=doc_id)


def _handle_chat(body: dict, forced_doc_id: str | None):
    question = (body.get("question") or "").strip()
    ok, message = guardrail_service.validate_user_query(question)
    if not ok:
        return _error(message)

    # Conversation: existing (owned) or new
    convo = get_owned_conversation(body["conversation_id"]) if body.get("conversation_id") else None

    # Documents: only ones the user owns and that are indexed
    requested_ids = [forced_doc_id] if forced_doc_id else body.get("document_ids")
    if requested_ids is not None and not (
        isinstance(requested_ids, list) and all(isinstance(x, str) for x in requested_ids)
    ):
        return _error("document_ids must be a list of ids.")
    if requested_ids is None and convo is not None:
        requested_ids = [d.public_id for d in convo.documents]
    documents = retrieval_service.resolve_documents(current_user.id, requested_ids or None)
    if requested_ids and len(documents) != len(set(requested_ids)):
        return _error("One or more selected documents aren't available or haven't finished processing.", 400)
    if not documents:
        return _error("Select at least one processed document to ask about.")

    model = _pick_model(body.get("model"), convo)
    if not model:
        return _error("No AI model is available. Choose a model and try again.", 503)

    use_web = bool(body.get("web_research"))
    if use_web and not exa_service.is_enabled(current_app.config):
        return _error("Web research isn't enabled on this server.", 400)

    owner_id = current_user.id
    cfg = current_app.config
    history = (
        [{"role": m.role, "content": m.content} for m in convo.messages.all()] if convo is not None else []
    )

    @stream_with_context
    def generate():
        try:
            passages = retrieval_service.retrieve(owner_id, question, documents)
        except Exception:
            current_app.logger.exception("Retrieval failed")
            yield _sse("error", {"message": "Couldn't search your documents. Try again."})
            return

        external = []
        if use_web:
            try:
                external = exa_service.search(cfg, question)
            except exa_service.ExaError as exc:
                yield _sse("notice", {"message": str(exc)})

        yield _sse(
            "meta",
            {
                "passages": len(passages),
                "insufficient_evidence": len(passages) == 0,
                "model": model,
                "flagged_passages": sum(1 for p in passages if p["flagged"]),
            },
        )

        messages = guardrail_service.build_grounded_messages(question, passages, history, external)
        parts: list[str] = []
        usage: dict = {}
        finished = False
        try:
            for event in openrouter_service.stream_chat(cfg, model, messages):
                if event["type"] == "delta":
                    parts.append(event["text"])
                    yield _sse("delta", {"text": event["text"]})
                elif event["type"] == "usage":
                    usage = event
                elif event["type"] == "error":
                    yield _sse("error", {"message": event["message"]})
                    return  # partial responses are never stored
                elif event["type"] == "done":
                    finished = True
        except GeneratorExit:
            return  # client disconnected: nothing is stored
        if not finished:
            return

        answer = "".join(parts)
        citations = retrieval_service.build_citations(passages, answer)
        web_sources = [{"tag": f"W{i}", "url": e["url"], "title": e["title"]} for i, e in enumerate(external, 1)]
        web_cited = [w for w in web_sources if f"[{w['tag']}]" in answer]

        conversation = convo
        if conversation is None:
            conversation = Conversation(user_id=owner_id, title=question[:80], model_id=model)
            conversation.documents = documents
            db.session.add(conversation)
            db.session.flush()
        else:
            conversation.model_id = model
        db.session.add_all(
            [
                Message(conversation_id=conversation.id, role="user", content=question),
                Message(
                    conversation_id=conversation.id,
                    role="assistant",
                    content=answer,
                    citations=citations,
                    external_sources=web_cited,
                    model_id=model,
                    prompt_tokens=usage.get("prompt_tokens"),
                    completion_tokens=usage.get("completion_tokens"),
                ),
            ]
        )
        db.session.commit()
        yield _sse("citations", {"document": citations, "external": web_cited})
        yield _sse("done", {"conversation_id": conversation.public_id})

    response = Response(generate(), mimetype="text/event-stream")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Accel-Buffering"] = "no"
    return response

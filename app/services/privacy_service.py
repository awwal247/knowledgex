# knowledgex/app/services/privacy_service.py
"""Privacy controls: personal-data export, conversation deletion, account deletion.

Account deletion is coordinated across stores in a safe order: the account is
first flagged (login stops working), then stored objects and vectors are
removed, then database rows. If object storage fails, the flag stays and
`process_pending_deletions` (run from the CLI or a scheduler) retries, so
nothing is half-deleted and silently forgotten.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from ..extensions import db
from ..models import AuditEvent, ConsentRecord, Conversation, Document, User
from . import vector_store
from .auth_service import audit
from .storage_service import StorageError, get_storage

log = logging.getLogger(__name__)


class PrivacyError(RuntimeError):
    """Message is safe to show to the user."""


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def export_personal_data(user: User) -> dict:
    """Everything the account holds, without secrets, storage paths or password data."""
    documents = Document.query.filter_by(user_id=user.id).order_by(Document.created_at).all()
    conversations = Conversation.query.filter_by(user_id=user.id).order_by(Conversation.created_at).all()
    consents = ConsentRecord.query.filter_by(user_id=user.id).order_by(ConsentRecord.accepted_at).all()
    events = AuditEvent.query.filter_by(user_id=user.id).order_by(AuditEvent.created_at).limit(1000).all()
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "username": user.username,
            "email": user.email,
            "theme": user.theme,
            "created_at": _iso(user.created_at),
        },
        "consents": [
            {"privacy_version": c.privacy_version, "terms_version": c.terms_version, "accepted_at": _iso(c.accepted_at)}
            for c in consents
        ],
        "documents": [
            {
                **doc.to_dict(),
                "checksum_sha256": doc.checksum_sha256,
                "versions": [v.to_dict() for v in doc.versions.all()],
            }
            for doc in documents
        ],
        "conversations": [
            {
                **convo.to_dict(),
                "messages": [m.to_dict() for m in convo.messages.all()],
            }
            for convo in conversations
        ],
        "security_events": [
            {"event": e.event_type, "resource_type": e.resource_type, "at": _iso(e.created_at)} for e in events
        ],
    }


def delete_conversation(user: User, conversation: Conversation) -> None:
    if conversation.user_id != user.id:
        raise PrivacyError("Conversation not found.")
    audit("conversation_deleted", user_id=user.id, resource_type="conversation", resource_id=conversation.public_id)
    db.session.delete(conversation)
    db.session.commit()


def delete_all_conversations(user: User) -> int:
    conversations = Conversation.query.filter_by(user_id=user.id).all()
    for conversation in conversations:
        db.session.delete(conversation)
    audit("conversations_deleted_all", user_id=user.id, detail=f"count={len(conversations)}")
    db.session.commit()
    return len(conversations)


def request_account_deletion(user: User) -> None:
    """Flag the account. From this point the user can no longer sign in."""
    if user.deletion_requested_at is None:
        user.deletion_requested_at = datetime.now(timezone.utc)
        audit("account_deletion_requested", user_id=user.id)
        db.session.commit()


def purge_user(user: User, config) -> None:
    """Delete stored objects, vectors and database rows for one flagged account."""
    if user.deletion_requested_at is None:
        raise PrivacyError("Account deletion hasn't been requested.")
    user_id, public_id = user.id, user.public_id

    # 1. Object storage first: a failure here leaves everything intact for a retry.
    try:
        get_storage(config).delete_prefix(public_id)
    except StorageError as exc:
        raise PrivacyError("Stored files couldn't be removed yet. Deletion will be retried.") from exc

    # 2. Vectors, then rows. Deleted explicitly so SQLite (no FK enforcement) behaves like PostgreSQL.
    vector_store.delete_user_vectors(user_id)
    for conversation in Conversation.query.filter_by(user_id=user_id).all():
        db.session.delete(conversation)
    for document in Document.query.filter_by(user_id=user_id).all():
        db.session.delete(document)
    ConsentRecord.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    db.session.flush()
    db.session.delete(user)
    # The audit trail keeps only that a deletion happened (no email, no content).
    audit("account_deleted", user_id=user_id)
    db.session.commit()


def process_pending_deletions(config) -> tuple[int, int]:
    """Retry every flagged account. Returns (deleted, still_pending)."""
    deleted = pending = 0
    for user in User.query.filter(User.deletion_requested_at.isnot(None)).all():
        try:
            purge_user(user, config)
            deleted += 1
        except PrivacyError:
            db.session.rollback()
            pending += 1
            log.warning("Account deletion still pending for user id %s", user.id)
    return deleted, pending

"""Ownership checks. Every document/conversation access goes through these.

A resource that exists but belongs to someone else returns 404, not 403, so
ids can't be probed for existence.
"""
from __future__ import annotations

from flask import abort
from flask_login import current_user

from ..models import Conversation, Document, DocumentVersion


def get_owned_document(public_id: str) -> Document:
    doc = Document.query.filter_by(public_id=public_id, user_id=current_user.id).first()
    if doc is None:
        abort(404)
    return doc


def get_owned_conversation(public_id: str) -> Conversation:
    convo = Conversation.query.filter_by(public_id=public_id, user_id=current_user.id).first()
    if convo is None:
        abort(404)
    return convo


def get_owned_version(document: Document, version_public_id: str) -> DocumentVersion:
    version = DocumentVersion.query.filter_by(
        public_id=version_public_id, document_id=document.id, owner_id=current_user.id
    ).first()
    if version is None:
        abort(404)
    return version

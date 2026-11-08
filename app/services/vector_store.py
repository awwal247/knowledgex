"""Vector storage and search.

Every query is scoped by owner_id and, optionally, a set of document ids, so a
user can never retrieve another user's chunks. PostgreSQL uses pgvector's
cosine distance operator; other databases (SQLite) use an in-process numpy scan.
"""
from __future__ import annotations

import numpy as np

from ..extensions import db
from ..models import Document, DocumentChunk


def add_chunks(document: Document, chunks, vectors, flags: list[bool]) -> int:
    rows = []
    for index, (chunk, vector, flagged) in enumerate(zip(chunks, vectors, flags)):
        rows.append(
            DocumentChunk(
                document_id=document.id,
                owner_id=document.user_id,
                chunk_index=index,
                chunk_text=chunk.text,
                embedding=vector,
                page_number=chunk.page_number,
                chunk_metadata=chunk.metadata,
                flagged_injection=flagged,
            )
        )
    db.session.add_all(rows)
    return len(rows)


def delete_document_vectors(document_id: int, owner_id: int) -> None:
    DocumentChunk.query.filter_by(document_id=document_id, owner_id=owner_id).delete(
        synchronize_session=False
    )


def delete_user_vectors(owner_id: int) -> None:
    DocumentChunk.query.filter_by(owner_id=owner_id).delete(synchronize_session=False)


def search(
    owner_id: int,
    query_vector: list[float],
    *,
    document_ids: list[int] | None = None,
    top_k: int = 8,
    min_score: float = 0.0,
) -> list[tuple[DocumentChunk, float]]:
    """Return (chunk, cosine_similarity) pairs, best first."""
    if document_ids is not None and not document_ids:
        return []

    if db.engine.dialect.name == "postgresql":
        return _search_pgvector(owner_id, query_vector, document_ids, top_k, min_score)
    return _search_local(owner_id, query_vector, document_ids, top_k, min_score)


def _search_pgvector(owner_id, query_vector, document_ids, top_k, min_score):
    distance = DocumentChunk.embedding.cosine_distance(query_vector)
    query = db.session.query(DocumentChunk, (1 - distance).label("score")).filter(
        DocumentChunk.owner_id == owner_id, DocumentChunk.embedding.isnot(None)
    )
    if document_ids is not None:
        query = query.filter(DocumentChunk.document_id.in_(document_ids))
    rows = query.order_by(distance).limit(top_k).all()
    return [(chunk, float(score)) for chunk, score in rows if score >= min_score]


def _search_local(owner_id, query_vector, document_ids, top_k, min_score):
    query = DocumentChunk.query.filter(
        DocumentChunk.owner_id == owner_id, DocumentChunk.embedding.isnot(None)
    )
    if document_ids is not None:
        query = query.filter(DocumentChunk.document_id.in_(document_ids))
    chunks = query.all()
    if not chunks:
        return []
    matrix = np.array([c.embedding for c in chunks], dtype=np.float32)
    q = np.array(query_vector, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1) * (np.linalg.norm(q) or 1.0)
    norms[norms == 0] = 1.0
    scores = (matrix @ q) / norms
    order = np.argsort(-scores)[:top_k]
    return [(chunks[i], float(scores[i])) for i in order if scores[i] >= min_score]

"""Retrieval: scoped semantic search that returns passages plus citation records."""
from __future__ import annotations

from flask import current_app

from ..models import Document
from . import vector_store
from .embedding_service import get_embedder


def resolve_documents(owner_id: int, public_ids: list[str] | None) -> list[Document]:
    """Resolve public ids to documents the user owns and that are indexed.

    Ids that don't belong to the user are silently dropped, never revealed.
    """
    query = Document.query.filter(Document.user_id == owner_id, Document.processing_status == "indexed")
    if public_ids:
        query = query.filter(Document.public_id.in_(public_ids))
    return query.all()


def retrieve(owner_id: int, question: str, documents: list[Document]) -> list[dict]:
    """Return passages for the question from the given (already authorised) documents."""
    if not documents:
        return []
    cfg = current_app.config
    embedder = get_embedder(cfg)
    query_vector = embedder.embed([question])[0]
    results = vector_store.search(
        owner_id,
        query_vector,
        document_ids=[d.id for d in documents],
        top_k=cfg["RETRIEVAL_TOP_K"],
        min_score=cfg["RETRIEVAL_MIN_SCORE"],
    )
    names = {d.id: d for d in documents}
    passages = []
    for chunk, score in results:
        doc = names[chunk.document_id]
        passages.append(
            {
                "chunk_id": chunk.id,
                "document_id": doc.public_id,
                "filename": (chunk.chunk_metadata or {}).get("filename") or doc.filename,
                "page_number": chunk.page_number,
                "metadata": chunk.chunk_metadata or {},
                "text": chunk.chunk_text,
                "score": round(score, 4),
                "flagged": bool(chunk.flagged_injection),
            }
        )
    return passages


def build_citations(passages: list[dict], answer_text: str) -> list[dict]:
    """Only cite passages the model actually referenced as [S<n>]; never invent citations."""
    import re

    cited = sorted({int(n) for n in re.findall(r"\[S(\d+)\]", answer_text)})
    citations = []
    for n in cited:
        if 1 <= n <= len(passages):
            p = passages[n - 1]
            citations.append(
                {
                    "tag": f"S{n}",
                    "document_id": p["document_id"],
                    "filename": p["filename"],
                    "page_number": p["page_number"],
                    "location": {k: v for k, v in p["metadata"].items() if k in ("sheet", "slide", "section", "rows")},
                    "snippet": p["text"][:240],
                }
            )
    return citations

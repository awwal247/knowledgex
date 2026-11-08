"""Document analysis.

Keyword extraction and spreadsheet/CSV numeric analysis run locally on the real
data. Everything else is produced by the model from retrieved document text that
is fenced as untrusted reference material.
"""
from __future__ import annotations

import io
import re
from collections import Counter

from ..models import Document, DocumentChunk
from . import guardrail_service, openrouter_service
from .storage_service import get_storage

MAX_CONTEXT_CHARS = 24000

LLM_TASKS = {
    "summary": "Write a clear summary of the whole document in under 250 words, then list its main sections.",
    "section_summary": "Summarise the section or topic named in the user focus. Quote page or section references.",
    "key_points": "List the 8 to 12 most important points as short bullets, each with a [S#] citation.",
    "extract": "Extract structured information (people, organisations, dates, amounts, obligations) as JSON with keys people, organisations, dates, amounts, obligations. Cite sources as [S#] inside string values.",
    "tables": "Describe each table in the document: what it shows, its columns, and notable rows. Cite [S#].",
    "inconsistencies": "Find contradictions or inconsistent figures, names or dates. For each, give both passages with [S#] citations. If none are found, say so.",
    "grammar": "List grammar, spelling and style problems with the original text, the fix, and a [S#] citation. Do not rewrite the whole document.",
    "structure": "Assess the document's structure: sections, ordering, gaps, redundancy and suggestions for improvement.",
}

_WORD = re.compile(r"[A-Za-z][A-Za-z'-]{2,}")
_STOP = set(
    "the and for are but not you all any can had her was one our out has have been from this that with they will "
    "their there which would about into than them then these those what when where who whom whose your more most "
    "other some such only also very just over under between during before after because while shall should could".split()
)


class AnalysisError(RuntimeError):
    pass


def _document_passages(doc: Document, max_chars: int = MAX_CONTEXT_CHARS) -> list[dict]:
    chunks = doc.chunks.order_by(DocumentChunk.chunk_index).all()
    passages, used = [], 0
    for chunk in chunks:
        if used + len(chunk.chunk_text) > max_chars:
            break
        used += len(chunk.chunk_text)
        passages.append(
            {
                "filename": (chunk.chunk_metadata or {}).get("filename") or doc.filename,
                "page_number": chunk.page_number,
                "metadata": chunk.chunk_metadata or {},
                "text": chunk.chunk_text,
                "flagged": bool(chunk.flagged_injection),
                "document_id": doc.public_id,
            }
        )
    return passages


def keywords(doc: Document, limit: int = 20) -> list[dict]:
    counts: Counter = Counter()
    for chunk in doc.chunks.all():
        words = [w.lower() for w in _WORD.findall(chunk.chunk_text)]
        words = [w for w in words if w not in _STOP]
        counts.update(words)
        counts.update(f"{a} {b}" for a, b in zip(words, words[1:]))
    # Prefer phrases that repeat; single words need more evidence.
    scored = [(term, n * (1.5 if " " in term else 1.0)) for term, n in counts.items() if n >= 2]
    scored.sort(key=lambda x: -x[1])
    return [{"term": t, "count": counts[t]} for t, _ in scored[:limit]]


def numeric_analysis(doc: Document, config) -> dict:
    """Column statistics computed from the actual file with pandas (spreadsheets and CSV only)."""
    import pandas as pd

    if doc.file_type not in {"xlsx", "xls", "csv", "ods"} or not doc.storage_path:
        raise AnalysisError("Numeric analysis is available for spreadsheet and CSV files.")
    data = get_storage(config).download(doc.storage_path)
    buf = io.BytesIO(data)
    if doc.file_type == "csv":
        sheets = {"csv": pd.read_csv(buf)}
    else:
        engine = "odf" if doc.file_type == "ods" else None
        sheets = pd.read_excel(buf, sheet_name=None, engine=engine)
    out = {}
    for name, frame in sheets.items():
        numeric = frame.select_dtypes(include="number")
        columns = {}
        for col in numeric.columns:
            series = numeric[col].dropna()
            if series.empty:
                continue
            columns[str(col)] = {
                "count": int(series.count()),
                "sum": float(series.sum()),
                "mean": float(series.mean()),
                "min": float(series.min()),
                "max": float(series.max()),
                "std": float(series.std()) if series.count() > 1 else 0.0,
            }
        out[str(name)] = {"rows": int(len(frame)), "columns": [str(c) for c in frame.columns], "numeric": columns}
    return out


def run_analysis(doc: Document, task: str, config, model: str, *, focus: str = "") -> dict:
    if doc.processing_status != "indexed":
        raise AnalysisError("This document hasn't finished processing.")

    if task == "keywords":
        return {"task": task, "keywords": keywords(doc)}
    if task == "numeric":
        return {"task": task, "result": numeric_analysis(doc, config)}
    if task not in LLM_TASKS:
        raise AnalysisError("Unknown analysis type.")

    passages = _document_passages(doc)
    if not passages:
        raise AnalysisError("No indexed text is available for this document.")
    instruction = LLM_TASKS[task]
    if focus:
        ok, message = guardrail_service.validate_user_query(focus)
        if not ok:
            raise AnalysisError(message)
        instruction += f"\nUser focus: {focus}"
    messages = guardrail_service.build_grounded_messages(instruction, passages, [])
    try:
        text = openrouter_service.complete(config, model, messages, max_tokens=1800, json_mode=(task == "extract"))
    except openrouter_service.OpenRouterError as exc:
        raise AnalysisError(str(exc)) from exc

    from .retrieval_service import build_citations

    return {
        "task": task,
        "result": text,
        "citations": build_citations(passages, text),
        "truncated": len(doc.chunks.all()) > len(passages),
    }


def compare_documents(docs: list[Document], config, model: str, *, focus: str = "") -> dict:
    if len(docs) < 2:
        raise AnalysisError("Select at least two documents to compare.")
    passages: list[dict] = []
    budget = MAX_CONTEXT_CHARS // len(docs)
    for doc in docs:
        if doc.processing_status != "indexed":
            raise AnalysisError(f"{doc.filename} hasn't finished processing.")
        passages.extend(_document_passages(doc, budget))
    instruction = "Compare these documents: key similarities, differences, and conflicting facts. Cite [S#] for every claim."
    if focus:
        instruction += f"\nUser focus: {focus}"
    messages = guardrail_service.build_grounded_messages(instruction, passages, [])
    try:
        text = openrouter_service.complete(config, model, messages, max_tokens=1800)
    except openrouter_service.OpenRouterError as exc:
        raise AnalysisError(str(exc)) from exc
    from .retrieval_service import build_citations

    return {"task": "compare", "result": text, "citations": build_citations(passages, text)}

"""Exa AI external research.

Only called when the user explicitly asks for web research. Results are returned
as untrusted external context with URLs, and are never mixed into document
citations.
"""
from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)


class ExaError(RuntimeError):
    """Message is safe to show to the user."""


def is_enabled(config) -> bool:
    return bool(config.get("EXA_API_KEY"))


def search(config, query: str, *, num_results: int = 5) -> list[dict]:
    if not is_enabled(config):
        raise ExaError("Web research isn't enabled on this server.")
    try:
        resp = requests.post(
            "https://api.exa.ai/search",
            headers={"x-api-key": config["EXA_API_KEY"], "Content-Type": "application/json"},
            json={
                "query": query[:500],
                "numResults": max(1, min(num_results, 8)),
                "contents": {"text": {"maxCharacters": 2000}},
            },
            timeout=30,
        )
    except requests.RequestException as exc:
        log.warning("Exa request failed: %s", type(exc).__name__)
        raise ExaError("Couldn't reach the web research provider.") from exc
    if resp.status_code == 429:
        raise ExaError("Web research is rate limited. Try again shortly.")
    if resp.status_code != 200:
        raise ExaError("Web research failed. Try again later.")
    try:
        items = resp.json().get("results", [])
    except ValueError as exc:
        raise ExaError("Web research returned a malformed response.") from exc
    results = []
    for item in items:
        url = item.get("url")
        if not url or not url.startswith(("http://", "https://")):
            continue
        results.append(
            {
                "url": url,
                "title": (item.get("title") or url)[:200],
                "text": (item.get("text") or "")[:2000],
            }
        )
    return results

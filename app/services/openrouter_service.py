# knowledgex/app/services/openrouter_service.py
"""OpenRouter integration (server-side only).

- Models are discovered dynamically from OpenRouter; no model ids are hardcoded.
- Streaming yields structured events: delta, usage, done, error.
- Provider failures are mapped to short user-safe messages.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Iterator

import requests

log = logging.getLogger(__name__)

_MODEL_CACHE: dict = {"at": 0.0, "models": []}
_CACHE_SECONDS = 600


class OpenRouterError(RuntimeError):
    """Message is safe to show to the user."""


def _headers(api_key: str) -> dict:
    return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}


def _friendly(status: int) -> str:
    return {
        401: "The AI provider rejected the server's credentials.",
        402: "The AI provider account has no remaining credit.",
        404: "That model is no longer available. Choose another model.",
        408: "The AI provider timed out. Try again.",
        429: "The AI provider is rate limiting requests. Wait a moment and retry.",
    }.get(status, "The AI provider returned an error. Try again or choose another model.")


def list_models(config, *, free_only: bool = False, force: bool = False) -> list[dict]:
    """Return a trimmed list of chat models, optionally only free ones."""
    now = time.time()
    if force or now - _MODEL_CACHE["at"] > _CACHE_SECONDS or not _MODEL_CACHE["models"]:
        try:
            resp = requests.get(f"{config['OPENROUTER_BASE_URL']}/models", timeout=20)
        except requests.RequestException as exc:
            log.warning("Model discovery failed: %s", type(exc).__name__)
            if _MODEL_CACHE["models"]:
                return _filter(_MODEL_CACHE["models"], free_only)
            raise OpenRouterError("Could not load the model list.") from exc
        if resp.status_code != 200:
            raise OpenRouterError("Could not load the model list.")
        try:
            raw = resp.json()["data"]
        except (KeyError, ValueError, TypeError) as exc:
            raise OpenRouterError("The model list was malformed.") from exc
        models = []
        for m in raw:
            pricing = m.get("pricing") or {}
            is_free = str(pricing.get("prompt", "1")) in ("0", "0.0") and str(
                pricing.get("completion", "1")
            ) in ("0", "0.0")
            out_mods = (m.get("architecture") or {}).get("output_modalities") or ["text"]
            if "text" not in out_mods:
                continue
            models.append(
                {
                    "id": m.get("id"),
                    "name": m.get("name") or m.get("id"),
                    "context_length": m.get("context_length"),
                    "free": is_free,
                    "provider": (m.get("id") or "").split("/")[0],
                }
            )
        _MODEL_CACHE.update(at=now, models=[m for m in models if m["id"]])
    return _filter(_MODEL_CACHE["models"], free_only)


def _filter(models: list[dict], free_only: bool) -> list[dict]:
    return [m for m in models if m["free"]] if free_only else list(models)


def is_known_model(config, model_id: str) -> bool:
    try:
        return any(m["id"] == model_id for m in list_models(config))
    except OpenRouterError:
        return False


def resolve_model(config, requested: str | None = None) -> str | None:
    """Return a usable model id: the requested one if OpenRouter lists it, else the first free model."""
    if requested:
        return requested if is_known_model(config, requested) else None
    try:
        free = list_models(config, free_only=True)
    except OpenRouterError:
        return None
    return free[0]["id"] if free else None


def stream_chat(config, model: str, messages: list[dict], *, max_tokens: int = 1500) -> Iterator[dict]:
    """Yield {"type": "delta"|"usage"|"done"|"error", ...}. Never raises mid-stream."""
    api_key = config.get("OPENROUTER_API_KEY")
    if not api_key:
        yield {"type": "error", "message": "AI inference is not configured on this server."}
        return
    try:
        resp = requests.post(
            f"{config['OPENROUTER_BASE_URL']}/chat/completions",
            headers=_headers(api_key),
            json={
                "model": model,
                "messages": messages,
                "stream": True,
                "max_tokens": max_tokens,
                "usage": {"include": True},
            },
            stream=True,
            timeout=(10, 60),
        )
    except requests.RequestException as exc:
        log.warning("OpenRouter connect failed: %s", type(exc).__name__)
        yield {"type": "error", "message": "Couldn't reach the AI provider."}
        return

    if resp.status_code != 200:
        resp.close()
        yield {"type": "error", "message": _friendly(resp.status_code)}
        return

    got_text = False
    try:
        for raw in resp.iter_lines(decode_unicode=True):
            if not raw or raw.startswith(":"):
                continue  # keep-alive comments
            if not raw.startswith("data:"):
                continue
            payload = raw[5:].strip()
            if payload == "[DONE]":
                break
            try:
                event = json.loads(payload)
            except ValueError:
                continue
            if "error" in event:
                yield {"type": "error", "message": "The AI provider stopped the response."}
                return
            for choice in event.get("choices", []):
                delta = (choice.get("delta") or {}).get("content")
                if delta:
                    got_text = True
                    yield {"type": "delta", "text": delta}
            if event.get("usage"):
                yield {
                    "type": "usage",
                    "prompt_tokens": event["usage"].get("prompt_tokens"),
                    "completion_tokens": event["usage"].get("completion_tokens"),
                }
    except requests.RequestException:
        yield {"type": "error", "message": "The connection to the AI provider was interrupted."}
        return
    finally:
        resp.close()

    if not got_text:
        yield {"type": "error", "message": "The model returned an empty response."}
        return
    yield {"type": "done"}


def complete(config, model: str, messages: list[dict], *, max_tokens: int = 1500, json_mode: bool = False) -> str:
    """Non-streaming completion for analysis and edit planning."""
    api_key = config.get("OPENROUTER_API_KEY")
    if not api_key:
        raise OpenRouterError("AI inference is not configured on this server.")
    body = {"model": model, "messages": messages, "max_tokens": max_tokens}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    try:
        resp = requests.post(
            f"{config['OPENROUTER_BASE_URL']}/chat/completions",
            headers=_headers(api_key),
            json=body,
            timeout=90,
        )
    except requests.RequestException as exc:
        raise OpenRouterError("Couldn't reach the AI provider.") from exc
    if resp.status_code != 200:
        raise OpenRouterError(_friendly(resp.status_code))
    try:
        text = resp.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise OpenRouterError("The AI provider returned a malformed response.") from exc
    if not text:
        raise OpenRouterError("The model returned an empty response.")
    return text

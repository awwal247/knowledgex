"""Embeddings.

Providers (set EMBEDDING_PROVIDER):
- "openrouter": real semantic embeddings from OpenRouter's embeddings endpoint
  using EMBEDDING_MODEL. Used in production.
- "local": a dependency-free lexical embedding (hashed word and bigram
  features, L2-normalised). It needs no network or API key, so local development
  works, but it matches on shared words, not meaning. Use "openrouter" for
  semantic retrieval quality.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re

import requests

log = logging.getLogger(__name__)

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are", "was", "were",
    "it", "this", "that", "with", "as", "at", "by", "be", "from", "what", "which", "who",
}


class EmbeddingError(RuntimeError):
    pass


class LocalEmbedder:
    name = "local"

    def __init__(self, dim: int = 384):
        self.dim = dim

    def _features(self, text: str):
        words = [w for w in _TOKEN.findall(text.lower()) if w not in _STOP]
        for w in words:
            yield w, 1.0
        for a, b in zip(words, words[1:]):
            yield f"{a}_{b}", 0.6

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * self.dim
            for feature, weight in self._features(text):
                digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
                h = int.from_bytes(digest, "big")
                idx = h % self.dim
                sign = 1.0 if (h >> 63) & 1 else -1.0
                vec[idx] += sign * weight
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out


class OpenRouterEmbedder:
    name = "openrouter"

    def __init__(self, api_key: str, model: str, base_url: str, dim: int):
        if not api_key:
            raise EmbeddingError("OPENROUTER_API_KEY is not configured")
        if not model:
            raise EmbeddingError("EMBEDDING_MODEL is not configured")
        self.api_key, self.model, self.base_url, self.dim = api_key, model, base_url.rstrip("/"), dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), 64):
            batch = texts[start : start + 64]
            try:
                resp = requests.post(
                    f"{self.base_url}/embeddings",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={"model": self.model, "input": batch},
                    timeout=60,
                )
            except requests.RequestException as exc:
                log.warning("Embedding request failed: %s", type(exc).__name__)
                raise EmbeddingError("Embedding provider is unreachable") from exc
            if resp.status_code == 429:
                raise EmbeddingError("Embedding provider rate limit reached")
            if resp.status_code != 200:
                raise EmbeddingError(f"Embedding provider returned {resp.status_code}")
            try:
                items = sorted(resp.json()["data"], key=lambda d: d["index"])
                batch_vectors = [item["embedding"] for item in items]
            except (KeyError, ValueError, TypeError) as exc:
                raise EmbeddingError("Embedding provider returned a malformed response") from exc
            if len(batch_vectors) != len(batch):
                raise EmbeddingError("Embedding provider returned the wrong number of vectors")
            vectors.extend(batch_vectors)
        if vectors and len(vectors[0]) != self.dim:
            raise EmbeddingError(
                f"Embedding size {len(vectors[0])} does not match EMBEDDING_DIM={self.dim}"
            )
        return vectors


def get_embedder(config):
    provider = (config.get("EMBEDDING_PROVIDER") or "").lower()
    dim = config.get("EMBEDDING_DIM", 384)
    if provider == "openrouter":
        return OpenRouterEmbedder(
            config.get("OPENROUTER_API_KEY", ""),
            config.get("EMBEDDING_MODEL", ""),
            config["OPENROUTER_BASE_URL"],
            dim,
        )
    if provider in ("", "local"):
        if config.get("ENV_NAME") == "production":
            raise EmbeddingError("A semantic EMBEDDING_PROVIDER is required in production")
        return LocalEmbedder(dim)
    raise EmbeddingError(f"Unknown EMBEDDING_PROVIDER: {provider}")

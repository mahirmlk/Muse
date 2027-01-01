"""Embedding adapters: deterministic fixture vectors + OpenAI (paid, gated).

Fixture vectors are a hashed bag-of-words so lexical/vector paths can be
exercised offline with cosine similarity. They carry no semantic quality and
are labelled as such everywhere they surface.
"""

from __future__ import annotations

import hashlib
import math
import re

import httpx

from app.adapters.base import assert_network_allowed
from app.config import Settings

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def fixture_dim(settings: Settings) -> int:
    return settings.embedding_dimensions or 64


class FixtureEmbedder:
    model_id = "fixture-hash-v1"

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for token in _TOKEN_RE.findall(text.lower()):
            digest = hashlib.md5(token.encode()).digest()  # noqa: S324 - fixture hashing only
            bucket = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[bucket] += sign
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


class OpenAIEmbedder:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.model_id = settings.embedding_model
        self.dim = settings.embedding_dimensions or 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        assert_network_allowed(self.settings, "openai")
        if not self.settings.openai_api_key or not self.settings.embedding_model:
            raise RuntimeError(
                "EMBEDDING_MODEL and OPENAI_API_KEY are required for paid embeddings."
            )
        response = httpx.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
            json={"model": self.settings.embedding_model, "input": texts},
            timeout=self.settings.http_timeout_seconds,
        )
        response.raise_for_status()
        data = sorted(response.json()["data"], key=lambda row: row["index"])
        return [[float(v) for v in row["embedding"]] for row in data]


def embedder_for(settings: Settings):
    """Fixture mode always uses the offline embedder (network blocked)."""
    if settings.integration_mode == "fixture" or not settings.embedding_model:
        return FixtureEmbedder(fixture_dim(settings))
    return OpenAIEmbedder(settings)


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a)) or 1.0
    norm_b = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (norm_a * norm_b)

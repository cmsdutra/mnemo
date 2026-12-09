"""Pluggable local embedding backends with zero-dependency fallback."""

from __future__ import annotations

import hashlib
import math
import os
import re
import struct
import unicodedata
from typing import Protocol


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _tokenize_for_hash(text: str) -> list[str]:
    norm = _strip_accents(text.lower())
    # Split camelCase and punctuation
    norm = re.sub(r"([a-z])([A-Z])", r"\1 \2", norm)
    words = re.findall(r"[a-z0-9_]{2,}", norm)
    features: list[str] = []
    for w in words:
        features.append(f"w:{w}")
        if len(w) >= 4:
            padded = f"<{w}>"
            for i in range(len(padded) - 2):
                features.append(f"g:{padded[i : i + 3]}")
    for i in range(len(words) - 1):
        features.append(f"b:{words[i]}_{words[i + 1]}")
    return features


class LocalHashEmbedder:
    """Zero-dependency deterministic subword + bigram hashed embedder.

    Provides offline fuzzy/morphological similarity in Portuguese and English
    without requiring external ML libraries or model downloads.
    """

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim
        self.name = f"local-hash-{dim}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            features = _tokenize_for_hash(text)
            for feat in features:
                digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
                h = int.from_bytes(digest[:4], "little")
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                weight = 1.5 if feat.startswith("w:") else (1.2 if feat.startswith("b:") else 0.7)
                vec[h % self.dim] += sign * weight
            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0.0:
                vec = [v / norm for v in vec]
            vectors.append(vec)
        return vectors


class FastEmbedBackend:
    """Optional local ONNX neural embeddings via fastembed (no PyTorch required)."""

    def __init__(self, model_name: str = "intfloat/multilingual-e5-small") -> None:
        from fastembed import TextEmbedding  # type: ignore[import-not-found]

        self._model = TextEmbedding(model_name=model_name)
        self.name = f"fastembed:{model_name}"
        sample = list(self._model.embed(["init"]))[0]
        self.dim = len(sample)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return [list(map(float, vec)) for vec in self._model.embed(texts)]


_CACHED_EMBEDDER: Embedder | None = None


def get_embedder(preference: str | None = None) -> Embedder:
    """Return the configured embedder (fastembed if available, else LocalHashEmbedder)."""
    global _CACHED_EMBEDDER
    pref = (preference or os.environ.get("MNEMO_EMBEDDER", "auto")).strip().lower()
    if pref == "local":
        return LocalHashEmbedder()
    if _CACHED_EMBEDDER is not None and pref == "auto":
        return _CACHED_EMBEDDER

    if pref in ("auto", "fastembed"):
        try:
            model = os.environ.get("MNEMO_EMBED_MODEL", "intfloat/multilingual-e5-small")
            backend: Embedder = FastEmbedBackend(model_name=model)
            _CACHED_EMBEDDER = backend
            return backend
        except ImportError:
            if pref == "fastembed":
                raise
    backend = LocalHashEmbedder()
    if pref == "auto":
        _CACHED_EMBEDDER = backend
    return backend


def pack_vector(vec: list[float]) -> bytes:
    """Serialize float vector into compact little-endian binary blob."""
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_vector(blob: bytes) -> list[float]:
    """Deserialize compact binary blob into float vector."""
    count = len(blob) // 4
    return list(struct.unpack(f"<{count}f", blob))


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)

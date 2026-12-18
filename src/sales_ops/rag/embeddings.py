"""Embedding functions for the vector store.

The default is Chroma's ONNX MiniLM embedder (downloads on first use). Tests
and offline runs inject :class:`HashEmbeddingFunction`, a deterministic
bag-of-words embedder that needs no model download.
"""

import hashlib
import math
import re
from typing import Protocol

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Common English stopwords — ignored so unrelated questions don't score high
# on shared function words.
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "being",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "he",
        "her",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "she",
        "should",
        "so",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "to",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    ]
)


class EmbeddingFunction(Protocol):
    """Anything Chroma accepts as an embedding function."""

    def __call__(self, input: list[str]) -> list[list[float]]: ...


class HashEmbeddingFunction:
    """Deterministic bag-of-words embedder (no model download).

    Each token hashes into one of ``dimensions`` buckets; the vector is the
    L2-normalized term-frequency vector. Cosine similarity then approximates
    lexical overlap — good enough for tests and offline development.
    """

    def __init__(self, dimensions: int = 384) -> None:
        self._dimensions = dimensions

    # Chroma's embedding-function protocol requires these.
    default_space = "cosine"

    def is_legacy(self) -> bool:
        return False

    def name(self) -> str:
        return "hash"

    def __call__(self, input: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in input]

    def embed_query(self, input: list[str]) -> list[list[float]]:
        return self(input)

    def embed_documents(self, input: list[str]) -> list[list[float]]:
        return self(input)

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self._dimensions
        for token in _TOKEN_RE.findall(text.lower()):
            if token in _STOPWORDS:
                continue
            digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
            index = int.from_bytes(digest, "big") % self._dimensions
            vector[index] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

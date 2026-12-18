"""RAG v2 retrieval upgrades: hybrid search, reranking, query rewriting.

Each upgrade is a pure function over retrieval results so it can be measured
independently against the v1 baseline.
"""

import re
from dataclasses import replace

from sales_ops.rag.chunking import Chunk
from sales_ops.rag.store import SearchResult

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Stopwords ignored by keyword scoring so "of"/"the" don't inflate relevance.
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "their",
        "there",
        "these",
        "they",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
    ]
)

# Small synonym map for query rewriting (deterministic, offline).
_SYNONYMS: dict[str, list[str]] = {
    "password": ["reset", "login", "credential"],
    "vpn": ["certificate", "gateway", "connection"],
    "invoice": ["billing", "payment", "charge"],
    "firewall": ["rules", "network", "filter"],
    "outage": ["503", "database", "down"],
    "leave": ["parental", "policy", "weeks"],
}


def rewrite_query(question: str) -> str:
    """Expand the question with synonyms of its key terms.

    Deterministic and offline: appends synonym terms for known keywords so
    retrieval matches documents that use different wording.
    """
    tokens = set(_TOKEN_RE.findall(question.lower()))
    extra: list[str] = []
    for token in tokens:
        extra.extend(_SYNONYMS.get(token, []))
    if not extra:
        return question
    return f"{question} {' '.join(sorted(set(extra)))}"


def _content_tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS}


def keyword_score(text: str, query: str) -> float:
    """Normalized token-overlap score between a chunk and the query."""
    query_tokens = _content_tokens(query)
    if not query_tokens:
        return 0.0
    text_tokens = _content_tokens(text)
    overlap = len(query_tokens & text_tokens)
    return overlap / len(query_tokens)


def hybrid_search(
    vector_results: list[SearchResult],
    chunks: list[Chunk],
    query: str,
    *,
    k: int = 4,
    alpha: float = 0.6,
) -> list[SearchResult]:
    """Merge vector results with keyword scores over all chunks.

    ``alpha`` weights the vector score; ``1 - alpha`` weights keyword overlap.
    Chunks not in the vector results get a vector score of 0.
    """
    vector_by_id = {r.chunk_id: r for r in vector_results}
    candidates: list[SearchResult] = []
    for chunk in chunks:
        vector = vector_by_id.get(chunk.id)
        vector_score = vector.score if vector else 0.0
        kw = keyword_score(chunk.text, query)
        combined = alpha * vector_score + (1 - alpha) * kw
        if combined <= 0:
            continue
        candidates.append(
            SearchResult(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=chunk.document_title,
                source_uri=chunk.source_uri,
                text=chunk.text,
                score=combined,
            )
        )
    candidates.sort(key=lambda r: r.score, reverse=True)
    return candidates[:k]


def rerank(
    results: list[SearchResult],
    query: str,
    *,
    vector_weight: float = 0.7,
    keyword_weight: float = 0.3,
) -> list[SearchResult]:
    """Re-score results by combining vector score and keyword overlap."""
    reranked = []
    for r in results:
        kw = keyword_score(r.text, query)
        # Normalize the combined score back into [0, 1]-ish range.
        combined = vector_weight * r.score + keyword_weight * kw
        reranked.append(replace(r, score=combined))
    reranked.sort(key=lambda r: r.score, reverse=True)
    return reranked

"""Chroma-backed vector store for corpus chunks."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chromadb
from chromadb.api import ClientAPI

from sales_ops.rag.chunking import Chunk
from sales_ops.rag.embeddings import EmbeddingFunction

COLLECTION_NAME = "sales_documents"


@dataclass(frozen=True)
class SearchResult:
    """One retrieved chunk with its similarity score."""

    chunk_id: str
    document_id: str
    document_title: str
    source_uri: str
    text: str
    score: float


class VectorStore:
    """Thin wrapper over a Chroma collection of document chunks."""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        embedding_function: EmbeddingFunction | None = None,
        collection: str = COLLECTION_NAME,
    ) -> None:
        if path is None:
            self._client: ClientAPI = chromadb.EphemeralClient()
        else:
            self._client = chromadb.PersistentClient(path=str(path))
        kwargs: dict[str, Any] = {"metadata": {"hnsw:space": "cosine"}}
        if embedding_function is not None:
            kwargs["embedding_function"] = embedding_function
        self._collection = self._client.get_or_create_collection(collection, **kwargs)

    def count(self) -> int:
        return self._collection.count()

    def upsert_chunks(self, chunks: list[Chunk]) -> int:
        """Insert or replace chunks; returns the number stored."""
        if not chunks:
            return 0
        self._collection.upsert(
            ids=[c.id for c in chunks],
            documents=[c.text for c in chunks],
            metadatas=[
                {
                    "document_id": c.document_id,
                    "document_title": c.document_title,
                    "source_uri": c.source_uri,
                    "chunk_index": c.index,
                }
                for c in chunks
            ],
        )
        return len(chunks)

    def search(
        self,
        query: str,
        *,
        k: int = 4,
        where: dict[str, Any] | None = None,
    ) -> list[SearchResult]:
        """Return the top-``k`` chunks for ``query`` by cosine similarity.

        ``where`` is an optional Chroma metadata filter (e.g. access control).
        """
        if self._collection.count() == 0:
            return []
        kwargs: dict[str, Any] = {"query_texts": [query], "n_results": k}
        if where is not None:
            kwargs["where"] = where
        result = self._collection.query(**kwargs)
        documents = result.get("documents") or [[]]
        metadatas = result.get("metadatas") or [[]]
        distances = result.get("distances") or [[]]
        ids = result.get("ids") or [[]]

        out: list[SearchResult] = []
        for i, doc_id in enumerate(ids[0]):
            meta = metadatas[0][i] if i < len(metadatas[0]) else {}
            distance = distances[0][i] if i < len(distances[0]) else 1.0
            out.append(
                SearchResult(
                    chunk_id=doc_id,
                    document_id=str(meta.get("document_id", "")),
                    document_title=str(meta.get("document_title", "")),
                    source_uri=str(meta.get("source_uri", "")),
                    text=documents[0][i] if i < len(documents[0]) else "",
                    score=max(0.0, 1.0 - float(distance)),
                )
            )
        return out

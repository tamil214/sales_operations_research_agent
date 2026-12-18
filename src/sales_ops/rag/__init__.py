"""Retrieval-augmented generation over the Sales Ops Research corpus.

Chunking, embedding, vector storage (Chroma), and the retrieve-augment-
generate loop behind ``POST /ask``.
"""

from sales_ops.rag.chunking import Chunk, chunk_corpus, chunk_document
from sales_ops.rag.pipeline import AskResult, RAGPipeline
from sales_ops.rag.store import SearchResult, VectorStore

__all__ = [
    "AskResult",
    "Chunk",
    "RAGPipeline",
    "SearchResult",
    "VectorStore",
    "chunk_corpus",
    "chunk_document",
]

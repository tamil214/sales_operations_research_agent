"""RAG v2 pipeline: hybrid retrieval + reranking + query rewriting.

Extends :class:`RAGPipeline` with the Day 12 upgrades. Each upgrade is
measured against the v1 baseline by the evaluation harness.
"""

import asyncio

from sales_ops.ingest.settings import Settings
from sales_ops.llm import LLMClient
from sales_ops.models import Corpus
from sales_ops.prompts.chat import RAG_ANSWER_USER_V1
from sales_ops.rag.chunking import Chunk, chunk_corpus
from sales_ops.rag.pipeline import AskResult, RAGPipeline
from sales_ops.rag.retrieval import hybrid_search, rerank, rewrite_query
from sales_ops.rag.store import VectorStore


class RAGPipelineV2(RAGPipeline):
    """RAG v2: query rewriting → hybrid retrieval → reranking → generate."""

    def __init__(
        self,
        store: VectorStore,
        llm_client: LLMClient | None,
        settings: Settings,
    ) -> None:
        super().__init__(store, llm_client, settings)
        self._chunks: list[Chunk] = []

    def index_corpus(self, corpus: Corpus) -> int:
        """Chunk, store, and keep the chunks for hybrid keyword search."""
        self._chunks = chunk_corpus(corpus)
        return self._store.upsert_chunks(self._chunks)

    async def ask(
        self,
        question: str,
        *,
        allowed_document_ids: list[str] | None = None,
        session_id: str | None = None,
    ) -> AskResult:
        """Answer with v2 retrieval: rewrite → hybrid → rerank → generate."""
        k = self._settings.rag_top_k
        rewritten = rewrite_query(question)
        where = {"document_id": {"$in": allowed_document_ids}} if allowed_document_ids else None
        # Retrieve a wider candidate set for hybrid + rerank.
        vector_results = await asyncio.to_thread(
            self._store.search, rewritten, k=k * 3, where=where
        )
        if not vector_results and not self._chunks:
            return AskResult(
                answer="I don't have any indexed documents to answer from yet.",
                grounded=False,
            )

        # Hybrid retrieval over allowed chunks (keyword + vector).
        allowed_chunks = (
            [c for c in self._chunks if c.document_id in allowed_document_ids]
            if allowed_document_ids
            else self._chunks
        )
        candidates = hybrid_search(vector_results, allowed_chunks, rewritten, k=k * 2, alpha=0.6)
        if not candidates:
            candidates = vector_results[:k]
        # Rerank the candidates.
        results = rerank(candidates, rewritten)[:k]
        if not results:
            return AskResult(
                answer="I couldn't find relevant information in the knowledge base.",
                grounded=False,
            )

        top_score = results[0].score
        threshold = self._settings.rag_min_score
        if top_score < threshold:
            return AskResult(
                answer=(
                    "I couldn't find relevant information in the knowledge base "
                    "to answer that question."
                ),
                grounded=False,
                top_score=top_score,
            )

        context = self._format_context(results)
        prompt = RAG_ANSWER_USER_V1.render(context=context, question=question)
        if self._llm is None:
            answer = self._extractive_answer(results)
        else:
            answer = await self._llm.complete_text(prompt)
        citations = self._citations(results)
        return AskResult(answer=answer, citations=citations, grounded=True, top_score=top_score)

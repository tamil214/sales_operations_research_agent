"""Retrieve-augment-generate pipeline for grounded Q&A."""

import asyncio
from dataclasses import dataclass, field

from sales_ops.ingest.settings import Settings
from sales_ops.llm import LLMClient
from sales_ops.models import Corpus
from sales_ops.prompts.chat import RAG_ANSWER_USER_V1
from sales_ops.rag.chunking import chunk_corpus
from sales_ops.rag.store import SearchResult, VectorStore


@dataclass(frozen=True)
class Citation:
    """A source cited by an answer."""

    document_id: str
    document_title: str
    source_uri: str
    chunk_id: str
    score: float


@dataclass(frozen=True)
class AskResult:
    """A grounded answer with citations, or an honest no-answer."""

    answer: str
    citations: list[Citation] = field(default_factory=list)
    grounded: bool = False
    top_score: float = 0.0


class RAGPipeline:
    """Indexes the corpus into a vector store and answers grounded questions."""

    def __init__(
        self,
        store: VectorStore,
        llm_client: LLMClient | None,
        settings: Settings,
    ) -> None:
        self._store = store
        self._llm = llm_client
        self._settings = settings

    def index_corpus(self, corpus: Corpus) -> int:
        """Chunk and upsert the corpus; returns the number of chunks stored."""
        chunks = chunk_corpus(corpus)
        return self._store.upsert_chunks(chunks)

    async def ask(
        self,
        question: str,
        *,
        allowed_document_ids: list[str] | None = None,
        session_id: str | None = None,
    ) -> AskResult:
        """Answer ``question`` from the corpus with citations.

        ``allowed_document_ids`` scopes retrieval for access control.
        ``session_id`` is accepted for interface parity with the LCEL
        pipeline (memory is only used there).
        """
        k = self._settings.rag_top_k
        where = {"document_id": {"$in": allowed_document_ids}} if allowed_document_ids else None
        results = await asyncio.to_thread(self._store.search, question, k=k, where=where)
        if not results:
            return AskResult(
                answer="I don't have any indexed documents to answer from yet.",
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
            # No LLM configured — return the retrieved passages as the answer.
            answer = self._extractive_answer(results)
        else:
            answer = await self._llm.complete_text(prompt)

        citations = self._citations(results)
        return AskResult(answer=answer, citations=citations, grounded=True, top_score=top_score)

    @staticmethod
    def _format_context(results: list[SearchResult]) -> str:
        parts = []
        for r in results:
            parts.append(f"[{r.document_id}] {r.document_title}\n{r.text}")
        return "\n\n---\n\n".join(parts)

    @staticmethod
    def _extractive_answer(results: list[SearchResult]) -> str:
        """Fallback answer when no LLM is configured: lead with the top passage."""
        top = results[0]
        return f"Based on {top.document_title}: {top.text.strip()}"

    @staticmethod
    def _citations(results: list[SearchResult]) -> list[Citation]:
        """Unique document citations, best score first."""
        seen: dict[str, Citation] = {}
        for r in results:
            if r.document_id not in seen:
                seen[r.document_id] = Citation(
                    document_id=r.document_id,
                    document_title=r.document_title,
                    source_uri=r.source_uri,
                    chunk_id=r.chunk_id,
                    score=r.score,
                )
        return list(seen.values())

"""LCEL refactor of the RAG pipeline (Day 13).

The hand-written retrieve → prompt → generate loop is expressed as composable
LangChain runnables: a retriever, a chat prompt, the model, and a parser —
combined with ``RunnableParallel`` so retrieval metadata (citations) survives
to the final answer. Conversational memory and LangSmith tracing layer on top.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable, RunnableLambda, RunnableParallel

from sales_ops.ingest.settings import Settings
from sales_ops.llm import LLMClient
from sales_ops.llm.chat_model import SalesOpsChatModel
from sales_ops.memory import ConversationMemory
from sales_ops.prompts.chat import RAG_ANSWER_SYSTEM_V1, RAG_ANSWER_USER_V2
from sales_ops.rag.chunking import Chunk
from sales_ops.rag.pipeline import AskResult, Citation
from sales_ops.rag.pipeline_v2 import RAGPipelineV2
from sales_ops.rag.store import SearchResult, VectorStore


class LCELRAGPipeline(RAGPipelineV2):
    """RAG v2 retrieval expressed as an LCEL chain with memory + tracing."""

    def __init__(
        self,
        store: VectorStore,
        llm_client: LLMClient | None,
        settings: Settings,
        memory: ConversationMemory | None = None,
    ) -> None:
        super().__init__(store, llm_client, settings)
        self._memory = memory
        self._chain = self._build_chain() if llm_client is not None else None

    # -- chain construction -------------------------------------------------

    def _build_chain(self) -> Runnable[dict[str, Any], AskResult]:
        """retriever | (answer branch ∥ meta branch) → AskResult."""
        retriever = RunnableLambda(self._retrieve)
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", RAG_ANSWER_SYSTEM_V1.template),
                ("human", RAG_ANSWER_USER_V2.template),
            ]
        )
        model = SalesOpsChatModel(llm_client=self._llm_client(), settings=self._settings)
        parser = StrOutputParser()
        answer_branch = prompt | model | parser
        meta_branch: Runnable[dict[str, Any], dict[str, Any]] = RunnableLambda(
            lambda s: {
                "results": s["results"],
                "top_score": s["top_score"],
                "grounded": s["grounded"],
                "early_answer": s.get("early_answer"),
            }
        )
        return (
            retriever
            | RunnableParallel(answer=answer_branch, meta=meta_branch)
            | RunnableLambda(self._finalize)
        )

    # -- runnable steps -----------------------------------------------------

    async def _retrieve(self, state: dict[str, Any]) -> dict[str, Any]:
        """Retriever runnable: v2 retrieval → context + metadata."""
        question = state["question"]
        history = state.get("history", "")
        allowed = state.get("allowed_document_ids")
        results, early = await self._retrieve_results(question, allowed)
        out: dict[str, Any] = {
            "question": question,
            "history": history,
            "results": results,
            "top_score": results[0].score if results else 0.0,
            "grounded": early is None,
        }
        if early is not None:
            out["early_answer"] = early
            out["context"] = ""
        else:
            out["context"] = self._format_context(results)
        return out

    async def _retrieve_results(
        self, question: str, allowed: list[str] | None
    ) -> tuple[list[SearchResult], str | None]:
        """Run v2 retrieval; return (results, early_answer_or_None)."""
        k = self._settings.rag_top_k
        rewritten = self._rewrite(question)
        where = {"document_id": {"$in": allowed}} if allowed else None
        vector_results = await asyncio.to_thread(
            self._store.search, rewritten, k=k * 3, where=where
        )
        if not vector_results and not self._chunks:
            return [], "I don't have any indexed documents to answer from yet."
        allowed_chunks = (
            [c for c in self._chunks if c.document_id in allowed] if allowed else self._chunks
        )
        candidates = self._hybrid(vector_results, allowed_chunks, rewritten, k * 2)
        if not candidates:
            candidates = vector_results[:k]
        results = self._rerank(candidates, rewritten)[:k]
        if not results:
            return [], "I couldn't find relevant information in the knowledge base."
        if results[0].score < self._settings.rag_min_score:
            return [], (
                "I couldn't find relevant information in the knowledge base "
                "to answer that question."
            )
        return results, None

    def _finalize(self, output: dict[str, Any]) -> AskResult:
        """Combine the answer branch with retrieval metadata."""
        meta = output["meta"]
        results: list[SearchResult] = meta["results"]
        if not meta["grounded"]:
            return AskResult(answer=meta["early_answer"] or "", grounded=False)
        answer = output["answer"]
        return AskResult(
            answer=answer,
            citations=self._citations(results),
            grounded=True,
            top_score=meta["top_score"],
        )

    # -- public API ---------------------------------------------------------

    async def ask(
        self,
        question: str,
        *,
        allowed_document_ids: list[str] | None = None,
        session_id: str | None = None,
    ) -> AskResult:
        """Answer via the LCEL chain, with optional conversational memory."""
        history = ""
        if session_id and self._memory is not None:
            history = self._memory.history_text(session_id)
        state = {
            "question": question,
            "history": history or "(no prior conversation)",
            "allowed_document_ids": allowed_document_ids,
        }
        if self._chain is None:
            # No LLM: fall back to the extractive v2 path.
            result = await super().ask(question, allowed_document_ids=allowed_document_ids)
        else:
            result = await self._chain.ainvoke(state)
        if session_id and self._memory is not None and result.grounded:
            self._memory.add(session_id, question, result.answer)
        return result

    async def ask_stream(
        self,
        question: str,
        *,
        allowed_document_ids: list[str] | None = None,
        session_id: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream the answer tokens, then yield a final metadata event."""
        history = ""
        if session_id and self._memory is not None:
            history = self._memory.history_text(session_id)
        state = {
            "question": question,
            "history": history or "(no prior conversation)",
            "allowed_document_ids": allowed_document_ids,
        }
        if self._chain is None:
            # No LLM: stream the extractive v2 answer as one token.
            result = await super().ask(question, allowed_document_ids=allowed_document_ids)
            yield {"type": "token", "text": result.answer}
            yield {
                "type": "done",
                "grounded": result.grounded,
                "citations": [self._citation_out(c) for c in result.citations],
                "top_score": result.top_score,
                "answer": result.answer,
            }
            return
        retriever = RunnableLambda(self._retrieve)
        retrieved = await retriever.ainvoke(state)
        if not retrieved["grounded"]:
            yield {"type": "token", "text": retrieved["early_answer"]}
            yield {"type": "done", "grounded": False, "citations": [], "top_score": 0.0}
            return
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", RAG_ANSWER_SYSTEM_V1.template),
                ("human", RAG_ANSWER_USER_V2.template),
            ]
        )
        model = SalesOpsChatModel(llm_client=self._llm_client(), settings=self._settings)
        parser = StrOutputParser()
        chain = prompt | model | parser
        answer_parts: list[str] = []
        async for chunk in chain.astream(retrieved):
            text = chunk if isinstance(chunk, str) else str(chunk)
            answer_parts.append(text)
            yield {"type": "token", "text": text}
        answer = "".join(answer_parts)
        results: list[SearchResult] = retrieved["results"]
        citations = [self._citation_out(c) for c in self._citations(results)]
        if session_id and self._memory is not None:
            self._memory.add(session_id, question, answer)
        yield {
            "type": "done",
            "grounded": True,
            "citations": citations,
            "top_score": retrieved["top_score"],
            "answer": answer,
        }

    # -- helpers ------------------------------------------------------------

    def _llm_client(self) -> LLMClient:
        """Return the LLM client, asserting it is configured."""
        assert self._llm is not None
        return self._llm

    def _rewrite(self, question: str) -> str:
        from sales_ops.rag.retrieval import rewrite_query

        return rewrite_query(question)

    def _hybrid(
        self,
        vector: list[SearchResult],
        chunks: list[Chunk],
        query: str,
        k: int,
    ) -> list[SearchResult]:
        from sales_ops.rag.retrieval import hybrid_search

        return hybrid_search(vector, chunks, query, k=k, alpha=0.6)

    def _rerank(self, candidates: list[SearchResult], query: str) -> list[SearchResult]:
        from sales_ops.rag.retrieval import rerank

        return rerank(candidates, query)

    def _citation_out(self, citation: Citation) -> dict[str, Any]:
        return {
            "document_id": citation.document_id,
            "document_title": citation.document_title,
            "source_uri": citation.source_uri,
            "chunk_id": citation.chunk_id,
            "score": citation.score,
        }

"""LangChain chat-model adapter over Sales Ops Research's reliable LLMClient.

Wraps :class:`sales_ops.llm.client.LLMClient` as a LangChain
``BaseChatModel`` so LCEL chains (prompt | model | parser) keep our retries,
cost cap, timeout, and telemetry instead of bypassing them.
"""

from collections.abc import AsyncIterator, Iterator, Mapping
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

from sales_ops.ingest.settings import Settings
from sales_ops.llm.client import LLMClient


class SalesOpsChatModel(BaseChatModel):
    """A LangChain chat model backed by :class:`LLMClient`."""

    llm_client: LLMClient
    settings: Settings

    @property
    def _llm_type(self) -> str:
        return "sales-llm-client"

    @property
    def _identifying_params(self) -> Mapping[str, Any]:
        return {"model": self.llm_client._provider.model}  # noqa: SLF001

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        import asyncio

        prompt = _messages_to_prompt(messages)
        text = asyncio.run(self.llm_client.complete_text(prompt))
        message = AIMessage(content=text)
        return ChatResult(generations=[ChatGeneration(message=message)])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        prompt = _messages_to_prompt(messages)
        text = await self.llm_client.complete_text(prompt)
        message = AIMessage(content=text)
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        raise NotImplementedError("use astream via _astream")

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        # The provider does not stream token-by-token; emit the full answer
        # as a single chunk so downstream SSE still delivers it end to end.
        prompt = _messages_to_prompt(messages)
        text = await self.llm_client.complete_text(prompt)
        yield ChatGenerationChunk(message=AIMessageChunk(content=text))


def _messages_to_prompt(messages: list[BaseMessage]) -> str:
    """Flatten chat messages into the single prompt our provider expects."""
    parts: list[str] = []
    for message in messages:
        role = getattr(message, "type", "user")
        content = message.content if isinstance(message.content, str) else str(message.content)
        if role == "system":
            parts.append(f"System: {content}")
        elif role == "ai":
            parts.append(f"Assistant: {content}")
        else:
            parts.append(content)
    return "\n\n".join(parts)

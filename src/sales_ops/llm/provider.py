"""Provider-abstracted LLM transport."""

from dataclasses import dataclass
from typing import Protocol

import httpx
from pydantic import SecretStr

from sales_ops.errors import LLMProviderError
from sales_ops.llm.schemas import LLMUsage
from sales_ops.prompts.chat import CHAT_SYSTEM_V1, JSON_SYSTEM_V1


@dataclass(frozen=True)
class LLMCompletion:
    """Raw text completion returned by a provider."""

    text: str
    usage: LLMUsage
    model: str


class LLMProvider(Protocol):
    """Interface every model provider implements."""

    model: str

    async def complete(self, prompt: str, *, max_tokens: int) -> LLMCompletion:
        """Return a raw text completion for ``prompt``."""
        ...

    async def complete_chat(self, prompt: str, *, max_tokens: int) -> LLMCompletion:
        """Return a free-text chat completion (no JSON mode)."""
        ...


class OpenAICompatibleProvider:
    """LLM provider for OpenAI-compatible ``/chat/completions`` APIs."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: SecretStr | None,
        model: str,
    ) -> None:
        self._client = client
        self._api_key = api_key
        self.model = model

    async def complete(self, prompt: str, *, max_tokens: int) -> LLMCompletion:
        headers = (
            {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
            if self._api_key is not None
            else {}
        )
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": JSON_SYSTEM_V1.template,
                },
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": max_tokens,
            "temperature": 0,
        }
        response = await self._client.post("/chat/completions", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
        return self._parse_completion(data)

    async def complete_chat(self, prompt: str, *, max_tokens: int) -> LLMCompletion:
        """Free-text chat completion — conversational, not JSON-mode."""
        headers = (
            {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
            if self._api_key is not None
            else {}
        )
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": CHAT_SYSTEM_V1.template,
                },
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.3,
        }
        response = await self._client.post("/chat/completions", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
        return self._parse_completion(data)

    def _parse_completion(self, data: object) -> LLMCompletion:
        if not isinstance(data, dict):
            msg = "provider response was not a JSON object"
            raise LLMProviderError(msg)

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            msg = "provider response did not include choices"
            raise LLMProviderError(msg)

        first = choices[0]
        if not isinstance(first, dict):
            msg = "provider choice was not an object"
            raise LLMProviderError(msg)

        message = first.get("message")
        if not isinstance(message, dict):
            msg = "provider message was not an object"
            raise LLMProviderError(msg)

        text = message.get("content")
        if not isinstance(text, str) or not text.strip():
            msg = "provider returned empty content"
            raise LLMProviderError(msg)

        usage_data = data.get("usage")
        prompt_tokens = 0
        completion_tokens = 0
        if isinstance(usage_data, dict):
            prompt_tokens = _as_int(usage_data.get("prompt_tokens"))
            completion_tokens = _as_int(usage_data.get("completion_tokens"))

        model = data.get("model")
        return LLMCompletion(
            text=text,
            usage=LLMUsage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
            model=model if isinstance(model, str) and model else self.model,
        )


def _as_int(value: object) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return 0

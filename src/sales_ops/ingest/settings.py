"""Environment-driven configuration for the ingestion pipeline.

All settings come from environment variables prefixed with ``SALES_``
(or a local ``.env`` file, which is gitignored). Secrets are held as
``SecretStr`` so they never leak into logs or reprs.
"""

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for Sales Ops Research."""

    model_config = SettingsConfigDict(
        env_prefix="SALES_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # REST source
    rest_base_url: str = "https://api.example.com"
    rest_api_key: SecretStr | None = None
    rest_timeout_seconds: float = Field(default=10.0, gt=0)
    rest_max_retries: int = Field(default=3, ge=0)
    rest_backoff_base_seconds: float = Field(default=0.5, ge=0)
    rest_page_size: int = Field(default=100, ge=1, le=1000)

    # LLM provider (OpenAI-compatible chat completions)
    llm_provider: Literal["openai-compatible", "disabled"] = "openai-compatible"
    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = Field(default=30.0, gt=0)
    llm_max_retries: int = Field(default=2, ge=0)
    llm_max_tokens: int = Field(default=500, ge=1)
    llm_max_cost_usd: float = Field(default=0.01, ge=0)
    llm_input_cost_per_1k_tokens: float = Field(default=0.00015, ge=0)
    llm_output_cost_per_1k_tokens: float = Field(default=0.0006, ge=0)
    llm_telemetry_path: str | None = None

    # RAG / vector store
    vector_db_path: str = ".sales_vectors"
    rag_top_k: int = Field(default=4, ge=1, le=20)
    rag_min_score: float = Field(default=0.25, ge=0.0, le=1.0)
    # "hash" = deterministic offline embedder; "onnx" = Chroma's MiniLM (downloads on first use)
    rag_embedding: Literal["hash", "onnx"] = "hash"

    # API / CORS (comma-separated origins allowed to call the service)
    cors_origins: str = "http://localhost:5173,http://localhost:4173"

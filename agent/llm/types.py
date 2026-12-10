"""Typed models, errors, and usage accounting for LLM provider calls."""
from __future__ import annotations

from enum import Enum
from typing import Any, Optional, Protocol

from pydantic import BaseModel, Field


class LLMErrorCategory(str, Enum):
    RATE_LIMITED = "rate_limited"
    QUOTA_EXHAUSTED = "quota_exhausted"
    PUBLIC_BUDGET_EXHAUSTED = "public_budget_exhausted"
    INVALID_CREDENTIALS = "invalid_credentials"
    UNSUPPORTED_MODEL = "unsupported_model"
    SERVER_ERROR = "server_error"
    TIMEOUT = "timeout"
    INVALID_OUTPUT = "invalid_output"
    CONFIG_ERROR = "config_error"


class LLMProviderError(RuntimeError):
    """Secret-free typed error from an LLM provider or configuration."""

    def __init__(
        self,
        category: LLMErrorCategory,
        safe_message: str,
        *,
        status_code: Optional[int] = None,
        retryable: bool = False,
        retry_after_s: Optional[float] = None,
        usage: Optional["LLMUsage"] = None,
    ) -> None:
        self.category = category
        self.safe_message = safe_message
        self.status_code = status_code
        self.retryable = retryable
        self.retry_after_s = retry_after_s
        self.usage = usage
        super().__init__(f"[{category.value}] {safe_message}")


class LLMUsage(BaseModel):
    """Honest provider-reported token & attempt accounting."""

    calls: int = Field(default=0, ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: Optional[int] = Field(default=None, ge=0)
    usage_available: bool = True

    def add(self, other: "LLMUsage") -> None:
        self.calls += other.calls
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        if other.reasoning_tokens is not None:
            self.reasoning_tokens = (self.reasoning_tokens or 0) + other.reasoning_tokens
        if not other.usage_available:
            self.usage_available = False


class LLMCallResult(BaseModel):
    raw_text: str
    parsed_json: Optional[dict[str, Any]] = None
    usage: LLMUsage = Field(default_factory=LLMUsage)
    latency_ms: float = 0.0
    model: str = ""
    provider: str = ""


class LLMProvider(Protocol):
    """Minimal protocol implemented by Gemini, Groq, OpenRouter, and Ollama adapters."""

    provider_name: str
    model_name: str

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
        timeout_s: float,
    ) -> LLMCallResult: ...

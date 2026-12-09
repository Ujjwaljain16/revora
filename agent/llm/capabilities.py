"""Model capability registry for provider parameter compatibility without speculative 400 calls."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelCapabilities:
    supports_response_schema: bool = True
    supports_thinking_budget: bool = True
    supports_system_instruction: bool = True
    supports_reasoning_effort: bool = False


_EXACT_CAPABILITIES: dict[tuple[str, str], ModelCapabilities] = {
    # Verified live: gemini-3.5-flash-lite rejects thinkingConfig.thinkingBudget=0 with HTTP 400 INVALID_ARGUMENT.
    ("gemini", "gemini-3.5-flash-lite"): ModelCapabilities(
        supports_response_schema=True,
        supports_thinking_budget=False,
        supports_system_instruction=True,
    ),
    ("gemini", "gemini-2.5-flash"): ModelCapabilities(
        supports_response_schema=True,
        supports_thinking_budget=True,
        supports_system_instruction=True,
    ),
    ("gemini", "gemini-3.5-flash"): ModelCapabilities(
        supports_response_schema=True,
        supports_thinking_budget=True,
        supports_system_instruction=True,
    ),
    ("groq", "qwen/qwen3.8-27b"): ModelCapabilities(
        supports_response_schema=True,
        supports_thinking_budget=False,
        supports_reasoning_effort=True,
    ),
    ("groq", "openai/gpt-oss-120b"): ModelCapabilities(
        supports_response_schema=True,
        supports_thinking_budget=False,
        supports_reasoning_effort=True,
    ),
    ("groq", "openai/gpt-oss-20b"): ModelCapabilities(
        supports_response_schema=True,
        supports_thinking_budget=False,
        supports_reasoning_effort=True,
    ),
}


def get_model_capabilities(provider: str, model: str) -> ModelCapabilities:
    """Return known capability flags for (provider, model), defaulting safely for unseen models."""
    p = provider.strip().lower()
    m = model.strip().lower()
    if (p, m) in _EXACT_CAPABILITIES:
        return _EXACT_CAPABILITIES[(p, m)]
    if p == "gemini" and "gemma" in m:
        return ModelCapabilities(
            supports_response_schema=True,
            supports_thinking_budget=False,
            supports_system_instruction=False,
        )
    if p == "groq":
        return ModelCapabilities(
            supports_response_schema=True,
            supports_thinking_budget=False,
            supports_reasoning_effort=True,
        )
    return ModelCapabilities()


def credential_fingerprint(api_key: str) -> str:
    """One-way truncated SHA-256 fingerprint for scoping circuit breakers without storing secrets."""
    stripped = (api_key or "").strip()
    if not stripped:
        return "anon"
    return hashlib.sha256(stripped.encode("utf-8")).hexdigest()[:12]

"""Environment-driven configuration for the Revora agent."""
from pathlib import Path
from typing import Literal, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_schema_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "schema"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Required grader / runtime environment contract
    mock_tools_url: str = "http://localhost:8081"
    llm_provider: str = "gemini"
    llm_model: str = "gemini-3.5-flash-lite"
    llm_api_key: str = ""

    # Optional provider base URL override (useful for Ollama or custom OpenAI-compatible proxies)
    llm_base_url: Optional[str] = None

    schema_dir: Path = _default_schema_dir()

    # Request-scoped monotonic deadline (< 120s evaluator timeout)
    request_deadline_s: float = 108.0
    # Reserved time for essential create_ticket execution
    commit_reserve_s: float = 24.0
    # Reserved time for slot_availability check before create_ticket
    slot_check_reserve_s: float = 8.0

    # Mock-tool HTTP client timeouts and bounded retry settings
    tool_connect_timeout_s: float = 3.0
    tool_read_timeout_s: float = 8.0
    tool_max_retries: int = 6
    tool_backoff_base_s: float = 0.25
    tool_backoff_max_s: float = 2.5
    tool_jitter_ratio: float = 0.25

    # LLM client timeouts, bounded retry, and rate limiting (0 = disabled unless set)
    llm_timeout_s: float = 25.0
    llm_max_retries: int = 2
    llm_backoff_base_s: float = 1.0
    llm_backoff_max_s: float = 12.0
    llm_rpm_limit: int = 0
    llm_tpm_limit: int = 0
    llm_thinking_budget: Optional[int] = 0
    llm_reasoning_effort: Optional[Literal["none", "low", "medium", "high"]] = "none"
    quota_breaker_cooldown_s: float = 3600.0

    # Intelligence pipeline configuration
    prompt_strategy: Literal[
        "direct_v1",
        "threadsense_v1",
        "direct_v2_compact",
        "threadsense_v2_compact",
        "direct_v3_compact",
        "direct_v4_compact",
    ] = "direct_v4_compact"
    context_mode: Literal["A_conv_only", "B_crm", "C_crm_norm"] = "A_conv_only"
    enable_targeted_verification: bool = True

    # Assumed urgency for days 7-9 (unspecified in ticket.schema.json)
    urgency_days_7_to_9: Literal["low", "medium", "high"] = "medium"

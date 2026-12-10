"""Typed LLM provider adapters (Gemini, Groq, OpenRouter, Ollama) & resilient client."""
from __future__ import annotations

import asyncio
import json
import random
import re
import time
from typing import Any, Callable, Optional

import httpx

from agent.config import Settings
from agent.context import RequestContext
from agent.llm.capabilities import credential_fingerprint, get_model_capabilities
from agent.llm.budget import provider_post, finalize_attempt_record, ATTEMPT_COUNTER, PUBLIC_BUDGET
from agent.llm.rate_limiter import AsyncRateLimiter, DailyQuotaCircuitBreaker
from agent.llm.types import (
    LLMCallResult,
    LLMErrorCategory,
    LLMProvider,
    LLMProviderError,
    LLMUsage,
)


def _scrub_secrets(text: str, secret: str) -> str:
    if secret and len(secret) >= 4:
        return text.replace(secret, "[REDACTED]")
    return text


def _parse_retry_after(headers: httpx.Headers) -> Optional[float]:
    val = headers.get("retry-after") or headers.get("Retry-After")
    if not val:
        return None
    try:
        return max(0.0, float(val.strip()))
    except ValueError:
        return None


def _extract_json_object(raw_text: str) -> Optional[dict[str, Any]]:
    """Parse JSON cleanly, stripping markdown fences if an open model emits them."""
    s = raw_text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    try:
        parsed = json.loads(s)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        # Try first {...} span if wrapped in stray text
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(s[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except ValueError:
                return None
        return None


def _to_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert standard JSON schema into Gemini responseSchema subset (no $defs/$schema/additionalProperties)."""
    defs = schema.get("$defs", {})

    def _conv(node: dict[str, Any]) -> dict[str, Any]:
        if "$ref" in node:
            ref_name = node["$ref"].split("/")[-1]
            return _conv(defs.get(ref_name, {"type": "object"}))

        if "anyOf" in node:
            non_null = [x for x in node["anyOf"] if x.get("type") != "null"]
            nullable = any(x.get("type") == "null" for x in node["anyOf"])
            base = _conv(non_null[0]) if non_null else {"type": "STRING"}
            if nullable:
                base["nullable"] = True
            return base

        t = node.get("type")
        type_map = {
            "string": "STRING",
            "integer": "INTEGER",
            "number": "NUMBER",
            "boolean": "BOOLEAN",
            "array": "ARRAY",
            "object": "OBJECT",
        }
        out: dict[str, Any] = {}
        if isinstance(t, str) and t in type_map:
            out["type"] = type_map[t]
        elif isinstance(t, list):
            non_null_t = [x for x in t if x != "null"]
            out["type"] = type_map.get(non_null_t[0], "STRING") if non_null_t else "STRING"
            if "null" in t:
                out["nullable"] = True

        if "enum" in node:
            out["enum"] = node["enum"]
        if "description" in node:
            out["description"] = node["description"]
        if "properties" in node and isinstance(node["properties"], dict):
            out["properties"] = {k: _conv(v) for k, v in node["properties"].items()}
        if "required" in node:
            out["required"] = node["required"]
        if "items" in node and isinstance(node["items"], dict):
            out["items"] = _conv(node["items"])
        return out

    return _conv(schema)


def _classify_http_error(
    *,
    provider: str,
    status_code: int,
    body_text: str,
    headers: httpx.Headers,
    secret: str,
) -> LLMProviderError:
    low = body_text.lower()
    clean_snippet = _scrub_secrets(body_text[:280].replace("\n", " "), secret)
    retry_after = _parse_retry_after(headers)

    if status_code in (401, 403):
        return LLMProviderError(
            LLMErrorCategory.INVALID_CREDENTIALS,
            f"{provider} authentication failed (HTTP {status_code}).",
            status_code=status_code,
            retryable=False,
        )
    if status_code == 400 and ("api key not valid" in low or "invalid api key" in low):
        return LLMProviderError(
            LLMErrorCategory.INVALID_CREDENTIALS,
            f"{provider} rejected API key (HTTP 400).",
            status_code=400,
            retryable=False,
        )
    if status_code == 404 or ("model" in low and ("not found" in low or "does not exist" in low or "decommissioned" in low)):
        return LLMProviderError(
            LLMErrorCategory.UNSUPPORTED_MODEL,
            f"{provider} model unavailable or unsupported (HTTP {status_code}): {clean_snippet}",
            status_code=status_code,
            retryable=False,
        )
    if status_code == 429:
        is_minute_limit = any(
            tok in low for tok in ("per minute", "per_minute", "perminute", "requestsperminute", "tokensperminute", "rpm", "tpm")
        )
        is_daily_limit = any(
            tok in low
            for tok in (
                "per day",
                "per_day",
                "perday",
                "requestsperday",
                "tokensperday",
                "rpd",
                "tpd",
                "daily",
                "insufficient_quota",
                "free-models-per-day",
            )
        )
        if is_daily_limit and not is_minute_limit:
            return LLMProviderError(
                LLMErrorCategory.QUOTA_EXHAUSTED,
                f"{provider} daily/account quota exhausted (HTTP 429): {clean_snippet}",
                status_code=429,
                retryable=False,
                retry_after_s=retry_after,
            )
        return LLMProviderError(
            LLMErrorCategory.RATE_LIMITED,
            f"{provider} rate limited (HTTP 429): {clean_snippet}",
            status_code=429,
            retryable=True,
            retry_after_s=retry_after,
        )
    if status_code >= 500:
        return LLMProviderError(
            LLMErrorCategory.SERVER_ERROR,
            f"{provider} server error (HTTP {status_code}).",
            status_code=status_code,
            retryable=True,
            retry_after_s=retry_after,
        )
    return LLMProviderError(
        LLMErrorCategory.SERVER_ERROR,
        f"{provider} request rejected (HTTP {status_code}): {clean_snippet}",
        status_code=status_code,
        retryable=False,
    )


class GeminiProvider:
    """Google Gemini API (v1beta generateContent) adapter via httpx."""

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient,
        model: str,
        api_key: str,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        thinking_budget: Optional[int] = 0,
    ) -> None:
        self.provider_name = "gemini"
        self.model_name = model
        self.credential_scope = credential_fingerprint(api_key)
        self._caps = get_model_capabilities("gemini", model)
        self._http = http_client
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._thinking_budget = thinking_budget
        self._disable_thinking_cfg = not self._caps.supports_thinking_budget

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
        timeout_s: float,
    ) -> LLMCallResult:
        url = f"{self._base_url}/models/{self.model_name}:generateContent"
        gen_cfg: dict[str, Any] = {
            "temperature": 0.0,
            "responseMimeType": "application/json",
            "responseSchema": _to_gemini_schema(json_schema),
        }
        if not self._disable_thinking_cfg and self._thinking_budget is not None:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": self._thinking_budget}

        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_cfg,
        }
        if self._caps.supports_system_instruction:
            body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        else:
            body["contents"][0]["parts"][0]["text"] = f"{system_prompt}\n\n{user_prompt}"
        headers = {"Content-Type": "application/json", "x-goog-api-key": self._api_key}
        attempts_made = 1
        t0 = time.perf_counter()
        counter_ctx = ATTEMPT_COUNTER.get()
        try:
            resp = await provider_post(
                self._http,
                url,
                json=body,
                headers=headers,
                timeout=httpx.Timeout(timeout_s),
                attempt_provider=self.provider_name,
                attempt_model=self.model_name,
            )
        except httpx.TimeoutException as exc:
            raise LLMProviderError(
                LLMErrorCategory.TIMEOUT,
                f"Gemini request timed out after {timeout_s:.1f}s.",
                retryable=True,
            ) from exc
        except httpx.TransportError as exc:
            raise LLMProviderError(
                LLMErrorCategory.SERVER_ERROR,
                f"Gemini transport error: {type(exc).__name__}",
                retryable=True,
            ) from exc

        active_aid = counter_ctx.get("last_attempt_id") if isinstance(counter_ctx, dict) else None
        if resp.status_code != 200:
            # Graceful fallback if model rejects thinkingConfig (some return generic 400 INVALID_ARGUMENT)
            if resp.status_code == 400 and "thinkingConfig" in gen_cfg and "api key" not in resp.text.lower():
                await finalize_attempt_record(active_aid, outcome="failed", http_status=resp.status_code, error_category="compatibility_rejected")
                gen_cfg.pop("thinkingConfig", None)
                self._disable_thinking_cfg = True
                attempts_made += 1
                try:
                    resp = await provider_post(
                        self._http,
                        url,
                        json=body,
                        headers=headers,
                        timeout=httpx.Timeout(timeout_s),
                        attempt_purpose="compatibility_fallback",
                        attempt_provider=self.provider_name,
                        attempt_model=self.model_name,
                    )
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    raise LLMProviderError(
                        LLMErrorCategory.TIMEOUT if isinstance(exc, httpx.TimeoutException) else LLMErrorCategory.SERVER_ERROR,
                        f"Gemini fallback request failed: {type(exc).__name__}",
                        retryable=True,
                    ) from exc
                active_aid = counter_ctx.get("last_attempt_id") if isinstance(counter_ctx, dict) else None
            if resp.status_code != 200:
                classified = _classify_http_error(
                    provider="gemini",
                    status_code=resp.status_code,
                    body_text=resp.text,
                    headers=resp.headers,
                    secret=self._api_key,
                )
                await finalize_attempt_record(
                    active_aid,
                    outcome="failed",
                    http_status=resp.status_code,
                    error_category=classified.category.value,
                )
                raise classified

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        data = resp.json()
        meta = data.get("usageMetadata") or {}
        has_usage = isinstance(meta, dict) and ("promptTokenCount" in meta or "candidatesTokenCount" in meta)
        prompt_tok = int(meta.get("promptTokenCount", 0) or 0)
        comp_tok = int(meta.get("candidatesTokenCount", 0) or 0)
        reas_tok = int(meta["thoughtsTokenCount"]) if "thoughtsTokenCount" in meta else None
        # Gemini reports visible candidates and thinking separately. Include
        # thinking once in the official total output count; retain its breakdown.
        comp_tok += reas_tok or 0
        usage = LLMUsage(
            calls=attempts_made,
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            reasoning_tokens=reas_tok,
            usage_available=has_usage if attempts_made == 1 else False,
        )

        candidates = data.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        raw_text = "".join(str(p.get("text", "")) for p in parts)
        parsed = _extract_json_object(raw_text)
        if parsed is None:
            await finalize_attempt_record(
                active_aid,
                outcome="failed",
                http_status=resp.status_code,
                error_category=LLMErrorCategory.INVALID_OUTPUT.value,
                prompt_tokens=prompt_tok,
                completion_tokens=comp_tok,
                reasoning_tokens=reas_tok,
                usage_available=has_usage,
            )
            raise LLMProviderError(
                LLMErrorCategory.INVALID_OUTPUT,
                "Gemini returned non-JSON or empty content.",
                retryable=True,
                status_code=200,
                usage=usage,
            )
        await finalize_attempt_record(
            active_aid,
            outcome="succeeded",
            http_status=resp.status_code,
            error_category=None,
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            reasoning_tokens=reas_tok,
            usage_available=has_usage,
        )

        return LLMCallResult(
            raw_text=raw_text,
            parsed_json=parsed,
            usage=usage,
            latency_ms=latency_ms,
            model=self.model_name,
            provider=self.provider_name,
        )


class OpenAICompatibleProvider:
    """Adapter for Groq, OpenRouter, and Ollama /v1/chat/completions endpoints."""

    def __init__(
        self,
        *,
        provider_name: str,
        http_client: httpx.AsyncClient,
        model: str,
        api_key: str,
        base_url: str,
        reasoning_effort: Optional[str] = None,
    ) -> None:
        self.provider_name = provider_name
        self.model_name = model
        self.credential_scope = credential_fingerprint(api_key)
        self._caps = get_model_capabilities(provider_name, model)
        self._http = http_client
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._reasoning_effort = reasoning_effort if self._caps.supports_reasoning_effort else None

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
        timeout_s: float,
    ) -> LLMCallResult:
        url = f"{self._base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        body: dict[str, Any] = {
            "model": self.model_name,
            "temperature": 0.0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "semantic_proposal",
                    "strict": False,
                    "schema": json_schema,
                },
            },
        }
        if self._reasoning_effort and self.provider_name == "groq":
            body["reasoning_effort"] = self._reasoning_effort

        attempts_made = 1
        t0 = time.perf_counter()
        counter_ctx = ATTEMPT_COUNTER.get()
        try:
            resp = await provider_post(
                self._http,
                url,
                json=body,
                headers=headers,
                timeout=httpx.Timeout(timeout_s),
                attempt_provider=self.provider_name,
                attempt_model=self.model_name,
            )
        except httpx.TimeoutException as exc:
            raise LLMProviderError(
                LLMErrorCategory.TIMEOUT,
                f"{self.provider_name} request timed out after {timeout_s:.1f}s.",
                retryable=True,
            ) from exc
        except httpx.TransportError as exc:
            raise LLMProviderError(
                LLMErrorCategory.SERVER_ERROR,
                f"{self.provider_name} transport error: {type(exc).__name__}",
                retryable=True,
            ) from exc

        active_aid = counter_ctx.get("last_attempt_id") if isinstance(counter_ctx, dict) else None
        # Graceful fallback if specific model rejects json_schema or reasoning_effort
        if resp.status_code == 400:
            low = resp.text.lower()
            retried_compat = False
            if "reasoning_effort" in low and "reasoning_effort" in body:
                body.pop("reasoning_effort", None)
                retried_compat = True
            if ("json_schema" in low or "response_format" in low) and body.get("response_format", {}).get("type") == "json_schema":
                body["response_format"] = {"type": "json_object"}
                retried_compat = True
            if retried_compat:
                await finalize_attempt_record(active_aid, outcome="failed", http_status=resp.status_code, error_category="compatibility_rejected")
                attempts_made += 1
                try:
                    resp = await provider_post(
                        self._http,
                        url,
                        json=body,
                        headers=headers,
                        timeout=httpx.Timeout(timeout_s),
                        attempt_purpose="compatibility_fallback",
                        attempt_provider=self.provider_name,
                        attempt_model=self.model_name,
                    )
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    raise LLMProviderError(
                        LLMErrorCategory.TIMEOUT if isinstance(exc, httpx.TimeoutException) else LLMErrorCategory.SERVER_ERROR,
                        f"{self.provider_name} fallback request failed: {type(exc).__name__}",
                        retryable=True,
                    ) from exc
                active_aid = counter_ctx.get("last_attempt_id") if isinstance(counter_ctx, dict) else None

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if resp.status_code != 200:
            classified = _classify_http_error(
                provider=self.provider_name,
                status_code=resp.status_code,
                body_text=resp.text,
                headers=resp.headers,
                secret=self._api_key,
            )
            await finalize_attempt_record(
                active_aid,
                outcome="failed",
                http_status=resp.status_code,
                error_category=classified.category.value,
            )
            raise classified

        data = resp.json()
        u = data.get("usage")
        has_usage = isinstance(u, dict) and ("prompt_tokens" in u or "completion_tokens" in u)
        details = (u.get("completion_tokens_details") or {}) if isinstance(u, dict) else {}
        prompt_tok = int(u.get("prompt_tokens", 0) or 0) if isinstance(u, dict) else 0
        comp_tok = int(u.get("completion_tokens", 0) or 0) if isinstance(u, dict) else 0
        reas_tok = (
            int(details["reasoning_tokens"])
            if isinstance(details, dict) and "reasoning_tokens" in details
            else None
        )
        usage = LLMUsage(
            calls=attempts_made,
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            reasoning_tokens=reas_tok,
            usage_available=has_usage if attempts_made == 1 else False,
        )

        choices = data.get("choices") or []
        msg = choices[0].get("message", {}) if choices else {}
        raw_text = str(msg.get("content") or "")
        parsed = _extract_json_object(raw_text)
        if parsed is None:
            await finalize_attempt_record(
                active_aid,
                outcome="failed",
                http_status=resp.status_code,
                error_category=LLMErrorCategory.INVALID_OUTPUT.value,
                prompt_tokens=prompt_tok,
                completion_tokens=comp_tok,
                reasoning_tokens=reas_tok,
                usage_available=has_usage,
            )
            raise LLMProviderError(
                LLMErrorCategory.INVALID_OUTPUT,
                f"{self.provider_name} returned non-JSON content.",
                retryable=True,
                status_code=200,
                usage=usage,
            )
        await finalize_attempt_record(
            active_aid,
            outcome="succeeded",
            http_status=resp.status_code,
            error_category=None,
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            reasoning_tokens=reas_tok,
            usage_available=has_usage,
        )

        return LLMCallResult(
            raw_text=raw_text,
            parsed_json=parsed,
            usage=usage,
            latency_ms=latency_ms,
            model=self.model_name,
            provider=self.provider_name,
        )


def build_llm_provider(settings: Settings, http_client: httpx.AsyncClient) -> LLMProvider:
    """Construct configured LLMProvider strictly; never silently falls back to M1 stub."""
    prov = settings.llm_provider.strip().lower()
    model = settings.llm_model.strip()
    key = settings.llm_api_key.strip()

    if prov == "gemini":
        if not key:
            raise LLMProviderError(
                LLMErrorCategory.CONFIG_ERROR,
                "LLM_API_KEY is required when LLM_PROVIDER=gemini.",
            )
        return GeminiProvider(
            http_client=http_client,
            model=model,
            api_key=key,
            base_url=settings.llm_base_url or "https://generativelanguage.googleapis.com/v1beta",
            thinking_budget=settings.llm_thinking_budget,
        )

    if prov == "groq":
        if not key:
            raise LLMProviderError(
                LLMErrorCategory.CONFIG_ERROR,
                "LLM_API_KEY is required when LLM_PROVIDER=groq.",
            )
        return OpenAICompatibleProvider(
            provider_name="groq",
            http_client=http_client,
            model=model,
            api_key=key,
            base_url=settings.llm_base_url or "https://api.groq.com/openai/v1",
            reasoning_effort=settings.llm_reasoning_effort,
        )

    if prov == "openrouter":
        if not key:
            raise LLMProviderError(
                LLMErrorCategory.CONFIG_ERROR,
                "LLM_API_KEY is required when LLM_PROVIDER=openrouter.",
            )
        return OpenAICompatibleProvider(
            provider_name="openrouter",
            http_client=http_client,
            model=model,
            api_key=key,
            base_url=settings.llm_base_url or "https://openrouter.ai/api/v1",
        )

    if prov == "ollama":
        return OpenAICompatibleProvider(
            provider_name="ollama",
            http_client=http_client,
            model=model,
            api_key=key,
            base_url=settings.llm_base_url or "http://localhost:11434/v1",
        )

    raise LLMProviderError(
        LLMErrorCategory.CONFIG_ERROR,
        f"Unsupported LLM_PROVIDER={settings.llm_provider!r}. Expected gemini, groq, openrouter, ollama, or explicit stub.",
    )


class ResilientLLMClient:
    """Wraps LLMProvider with RPM/TPM pacing, Retry-After handling, deadline safety, and Flight Recorder logging."""

    def __init__(
        self,
        provider: LLMProvider,
        settings: Settings,
        *,
        rate_limiter: Optional[AsyncRateLimiter] = None,
        quota_breaker: Optional[DailyQuotaCircuitBreaker] = None,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
        rng: Optional[random.Random] = None,
    ) -> None:
        self._provider = provider
        self._settings = settings
        self._limiter = rate_limiter or AsyncRateLimiter(
            rpm_limit=settings.llm_rpm_limit,
            tpm_limit=settings.llm_tpm_limit,
            sleep_fn=sleep_fn,
        )
        self._quota_breaker = quota_breaker or DailyQuotaCircuitBreaker(
            default_cooldown_s=settings.quota_breaker_cooldown_s
        )
        self._sleep = sleep_fn
        self._rng = rng or random.Random()

    async def call_json(
        self,
        ctx: RequestContext,
        *,
        stage: str,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
        reserve_slot_check: bool = True,
    ) -> tuple[Optional[LLMCallResult], LLMUsage, Optional[LLMProviderError]]:
        """Execute bounded LLM call respecting request deadline & rate limits.

        Never waits for a Retry-After longer than remaining LLM budget.
        Accumulates exact attempt count and available usage across retries.
        """
        reserve_s = self._settings.slot_check_reserve_s if reserve_slot_check else 0.0
        max_attempts = max(1, self._settings.llm_max_retries + 1)
        total_usage = LLMUsage()
        est_tokens = max(100, (len(system_prompt) + len(user_prompt)) // 3 + 220)
        last_err: Optional[LLMProviderError] = None

        cred_scope = getattr(self._provider, "credential_scope", "default")
        breaker_reason = self._quota_breaker.check(
            self._provider.provider_name,
            self._provider.model_name,
            credential_scope=cred_scope,
        )
        if breaker_reason is not None:
            err = LLMProviderError(
                LLMErrorCategory.QUOTA_EXHAUSTED,
                f"Daily quota circuit breaker open: {breaker_reason}",
                status_code=429,
                retryable=False,
            )
            ctx.record(
                "quota_circuit_breaker_open",
                stage=stage,
                outcome="quota_exhausted",
                metadata={
                    "provider": self._provider.provider_name,
                    "model": self._provider.model_name,
                    "credential_scope": cred_scope,
                },
            )
            return None, total_usage, err

        for attempt in range(1, max_attempts + 1):
            llm_budget = ctx.remaining_for_llm_s(reserve_for_slot_check_s=reserve_s)
            if llm_budget <= 1.0:
                err = LLMProviderError(
                    LLMErrorCategory.TIMEOUT,
                    "Insufficient deadline budget before LLM call (preserving commit & slot reserves).",
                )
                ctx.record(
                    "llm_deadline_exhausted",
                    stage=stage,
                    outcome="deadline_exhausted",
                    metadata={"attempt": attempt, "remaining_s": round(ctx.remaining_s(), 2)},
                )
                return None, total_usage, last_err or err

            acquired, waited_s = await self._limiter.acquire(
                estimated_tokens=est_tokens,
                max_wait_s=max(0.0, llm_budget - 1.0),
            )
            if not acquired:
                err = LLMProviderError(
                    LLMErrorCategory.RATE_LIMITED,
                    "Local rate-limiter wait would exceed remaining LLM deadline.",
                )
                ctx.record(
                    "llm_rate_limit_wait_aborted",
                    stage=stage,
                    outcome="deadline_exhausted",
                    metadata={"attempt": attempt, "waited_s": round(waited_s, 2)},
                )
                return None, total_usage, err

            call_budget = ctx.remaining_for_llm_s(reserve_for_slot_check_s=reserve_s)
            timeout_s = max(1.0, min(self._settings.llm_timeout_s, call_budget))

            ctx.record(
                "llm_call_started",
                stage=stage,
                outcome="started",
                metadata={
                    "provider": self._provider.provider_name,
                    "model": self._provider.model_name,
                    "attempt": attempt,
                },
            )
            purpose = (
                "retry"
                if attempt > 1
                else (
                    "verification"
                    if stage == "semantic_verification"
                    else ("repair" if "repair" in stage else "primary")
                )
            )
            counter = {
                "calls": 0,
                "ctx": ctx,
                "stage": stage,
                "purpose": purpose,
                "provider": self._provider.provider_name,
                "model": self._provider.model_name,
            }
            counter_token = ATTEMPT_COUNTER.set(counter)
            try:
                try:
                    res = await asyncio.wait_for(self._provider.generate_json(
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        json_schema=json_schema,
                        timeout_s=timeout_s,
                    ), timeout=timeout_s)
                except (ValueError, TypeError, AttributeError, IndexError) as exc:
                    # Envelope/usage/choice validation errors are external response
                    # failures, not uncontrolled API exceptions. Never log the body.
                    raise LLMProviderError(LLMErrorCategory.INVALID_OUTPUT,
                        "Provider returned malformed response data.", retryable=True, status_code=200) from exc
                if counter["calls"]:
                    res.usage.calls = counter["calls"]
                total_usage.add(res.usage)
                actual_toks = res.usage.prompt_tokens + res.usage.completion_tokens
                if actual_toks > est_tokens:
                    await self._limiter.record_actual_tokens(actual_toks - est_tokens)
                ctx.record(
                    "llm_call_completed",
                    stage=stage,
                    outcome="confirmed",
                    metadata={
                        "attempt": attempt,
                        "latency_ms": res.latency_ms,
                        "prompt_tokens": res.usage.prompt_tokens,
                        "completion_tokens": res.usage.completion_tokens,
                        "reasoning_tokens": res.usage.reasoning_tokens,
                    },
                )
                return res, total_usage, None
            except (LLMProviderError, TimeoutError) as exc:
                if isinstance(exc, TimeoutError):
                    exc = LLMProviderError(LLMErrorCategory.TIMEOUT, "Provider exceeded remaining inference budget.", retryable=True)
                last_err = exc
                # Invalid semantic text can still have genuine token metadata.
                if exc.usage is not None:
                    failed_usage = exc.usage.model_copy()
                    if counter["calls"]: failed_usage.calls = counter["calls"]
                    total_usage.add(failed_usage)
                else:
                    total_usage.calls += counter["calls"] if counter["calls"] or PUBLIC_BUDGET.get() else 1
                    total_usage.usage_available = False
                if exc.status_code is not None:
                    await finalize_attempt_record(counter.get("last_attempt_id"), outcome="failed",
                        http_status=exc.status_code, error_category=exc.category.value,
                        prompt_tokens=exc.usage.prompt_tokens if exc.usage else None,
                        completion_tokens=exc.usage.completion_tokens if exc.usage else None,
                        reasoning_tokens=exc.usage.reasoning_tokens if exc.usage else None,
                        usage_available=bool(exc.usage and exc.usage.usage_available))
                ctx.record(
                    "llm_call_failed",
                    stage=stage,
                    outcome=exc.category.value,
                    metadata={
                        "attempt": attempt,
                        "status_code": exc.status_code,
                        "retryable": exc.retryable,
                        "error": exc.safe_message,
                        "prompt_tokens": exc.usage.prompt_tokens if exc.usage else 0,
                        "completion_tokens": exc.usage.completion_tokens if exc.usage else 0,
                    },
                )
                if not exc.retryable or attempt >= max_attempts:
                    if exc.category == LLMErrorCategory.QUOTA_EXHAUSTED:
                        self._quota_breaker.trip(
                            self._provider.provider_name,
                            self._provider.model_name,
                            reason=exc.safe_message,
                            credential_scope=cred_scope,
                            cooldown_s=exc.retry_after_s,
                        )
                    return None, total_usage, exc

                post_budget = ctx.remaining_for_llm_s(reserve_for_slot_check_s=reserve_s)
                if exc.retry_after_s is not None:
                    if exc.retry_after_s > max(0.0, post_budget - 1.5):
                        ctx.record(
                            "llm_retry_aborted_retry_after",
                            stage=stage,
                            outcome="retry_after_exceeds_deadline",
                            metadata={"retry_after_s": exc.retry_after_s, "remaining_llm_s": round(post_budget, 2)},
                        )
                        return None, total_usage, exc
                    delay = exc.retry_after_s
                else:
                    base = min(
                        self._settings.llm_backoff_max_s,
                        self._settings.llm_backoff_base_s * (2 ** (attempt - 1)),
                    )
                    delay = max(0.1, base + base * 0.2 * (2 * self._rng.random() - 1.0))
                    if delay > max(0.0, post_budget - 1.5):
                        return None, total_usage, exc

                ctx.record(
                    "llm_retry_scheduled",
                    stage=stage,
                    outcome="retrying",
                    metadata={"attempt": attempt, "delay_s": round(delay, 2)},
                )
                await self._sleep(delay)
            finally:
                ATTEMPT_COUNTER.reset(counter_token)

        return None, total_usage, last_err

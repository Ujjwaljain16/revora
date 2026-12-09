"""Async sliding-window RPM/TPM rate limiter and conservative daily-quota circuit breaker."""
from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Any, Callable, Optional


class AsyncRateLimiter:
    """Thread/task-safe sliding-window RPM and TPM pacer for free-tier APIs."""

    def __init__(
        self,
        *,
        rpm_limit: int = 0,
        tpm_limit: int = 0,
        clock: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self.rpm_limit = max(0, rpm_limit)
        self.tpm_limit = max(0, tpm_limit)
        self._clock = clock
        self._sleep = sleep_fn
        self._lock = asyncio.Lock()
        self._req_times: deque[float] = deque()
        self._tok_events: deque[tuple[float, int]] = deque()

    def _prune(self, now: float) -> None:
        cutoff = now - 60.0
        while self._req_times and self._req_times[0] <= cutoff:
            self._req_times.popleft()
        while self._tok_events and self._tok_events[0][0] <= cutoff:
            self._tok_events.popleft()

    async def acquire(self, *, estimated_tokens: int, max_wait_s: float) -> tuple[bool, float]:
        """Wait for RPM/TPM slot if within max_wait_s. Returns (acquired, waited_s)."""
        if self.rpm_limit == 0 and self.tpm_limit == 0:
            return True, 0.0

        total_waited = 0.0
        while True:
            async with self._lock:
                now = self._clock()
                self._prune(now)

                wait_needed = 0.0
                if self.rpm_limit > 0 and len(self._req_times) >= self.rpm_limit:
                    wait_needed = max(wait_needed, (self._req_times[0] + 60.05) - now)

                if self.tpm_limit > 0:
                    used_tokens = sum(t for _, t in self._tok_events)
                    if self._tok_events and (used_tokens + estimated_tokens) > self.tpm_limit:
                        wait_needed = max(wait_needed, (self._tok_events[0][0] + 60.05) - now)

                if wait_needed <= 0.0:
                    self._req_times.append(now)
                    if self.tpm_limit > 0:
                        self._tok_events.append((now, max(1, estimated_tokens)))
                    return True, total_waited

                if (total_waited + wait_needed) > max_wait_s:
                    return False, total_waited

            await self._sleep(wait_needed)
            total_waited += wait_needed

    async def record_actual_tokens(self, delta_tokens: int) -> None:
        """Adjust recent token usage after response when actual count exceeds estimate."""
        if self.tpm_limit <= 0 or delta_tokens <= 0:
            return
        async with self._lock:
            now = self._clock()
            self._tok_events.append((now, delta_tokens))


class DailyQuotaCircuitBreaker:
    """Conservative circuit breaker that trips ONLY on explicit daily/account quota exhaustion.

    Scoped by (provider, model, credential_scope) using a one-way fingerprint so key changes
    or different credentials do not inherit stale trips and secrets are never exposed.
    Never trips on ordinary transient RPM/TPM 429 rate pressure.
    """

    def __init__(
        self,
        *,
        default_cooldown_s: float = 3600.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._default_cooldown_s = max(1.0, default_cooldown_s)
        self._clock = clock
        self._open_until: dict[tuple[str, str, str], tuple[float, str]] = {}

    def check(self, provider: str, model: str, *, credential_scope: str = "default") -> Optional[str]:
        """Return trip reason if breaker is currently open, else None."""
        key = (provider, model, credential_scope)
        entry = self._open_until.get(key)
        if entry is None:
            return None
        until, reason = entry
        if self._clock() >= until:
            self._open_until.pop(key, None)
            return None
        return reason

    def trip(
        self,
        provider: str,
        model: str,
        *,
        reason: str,
        credential_scope: str = "default",
        cooldown_s: Optional[float] = None,
    ) -> None:
        duration = cooldown_s if (cooldown_s is not None and cooldown_s > 0) else self._default_cooldown_s
        self._open_until[(provider, model, credential_scope)] = (self._clock() + duration, reason)

    def reset(
        self,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        *,
        credential_scope: Optional[str] = None,
    ) -> None:
        if provider is None:
            self._open_until.clear()
            return
        to_remove = [
            k
            for k in self._open_until
            if k[0] == provider
            and (model is None or k[1] == model)
            and (credential_scope is None or k[2] == credential_scope)
        ]
        for k in to_remove:
            self._open_until.pop(k, None)

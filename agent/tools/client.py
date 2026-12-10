"""Resilient async client for Trackaroo mock-tools server.

Guarantees:
- Never calls /admin/* endpoints.
- Uses one deterministic, namespaced Idempotency-Key per (dealership, thread_id).
- Retries 503/timeouts with immutable payload & same Idempotency-Key.
- On definitive 409 slot_full, mutates payload slot_id=None while keeping the SAME key.
- Respects monotonic request deadlines (non-commit ops respect commit reserve).
"""
from __future__ import annotations

import asyncio
import hashlib
import random
import logging
import sqlite3
from typing import Any, Callable, Optional

import httpx
from pydantic import BaseModel

from agent.config import Settings
from agent.context import RequestContext
from agent.models import (
    ActionOutcome,
    CustomerRecord,
    SlotAvailabilityRecord,
    TicketCreationAck,
)


def derive_idempotency_key(dealership: str, thread_id: str) -> str:
    """Return one deterministic, namespaced key per logical thread."""
    raw = f"{dealership.strip()}\n{thread_id.strip()}".encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()[:24]
    return f"revora-v1-{digest}"


class LookupResult(BaseModel):
    outcome: ActionOutcome
    customer: Optional[CustomerRecord] = None
    matches: list[CustomerRecord] = []
    reason: Optional[str] = None
    attempts: int = 0


class SlotCheckResult(BaseModel):
    outcome: ActionOutcome
    slot: Optional[SlotAvailabilityRecord] = None
    slots: list[SlotAvailabilityRecord] = []
    reason: Optional[str] = None
    attempts: int = 0


class CreateTicketResult(BaseModel):
    outcome: ActionOutcome
    ack: Optional[TicketCreationAck] = None
    reason: Optional[str] = None
    attempts: int = 0
    replay_detected: bool = False


class MockToolsClient:
    """Async HTTP client wrapping /customer_lookup, /slot_availability, /create_ticket."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        settings: Settings,
        *,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
        rng: Optional[random.Random] = None,
        operation_store: Any = None,
    ) -> None:
        self._http = http_client
        self._base_url = settings.mock_tools_url.rstrip("/")
        self._settings = settings
        self._sleep = sleep_fn
        self._rng = rng or random.Random()
        self._operation_store = operation_store
        self._pending_commits: dict[str, dict[str, Any]] = {}

    def _compute_backoff(self, attempt: int, budget_s: float) -> float:
        base = min(
            self._settings.tool_backoff_max_s,
            self._settings.tool_backoff_base_s * (2 ** max(0, attempt - 1)),
        )
        jitter = base * self._settings.tool_jitter_ratio * (2 * self._rng.random() - 1.0)
        delay = max(0.05, base + jitter)
        return min(delay, max(0.0, budget_s - 0.1))

    def _clamped_timeout(self, budget_s: float) -> httpx.Timeout:
        read_limit = max(0.1, min(self._settings.tool_read_timeout_s, budget_s))
        connect_limit = max(0.1, min(self._settings.tool_connect_timeout_s, read_limit))
        return httpx.Timeout(
            connect=connect_limit,
            read=read_limit,
            write=connect_limit,
            pool=connect_limit,
        )

    @staticmethod
    def _safe_json(resp: httpx.Response) -> Any:
        try:
            return resp.json()
        except ValueError:
            return None

    async def _request_with_retry(
        self,
        ctx: RequestContext,
        *,
        method: str,
        path: str,
        stage: str,
        reserve_commit_budget: bool,
        params: Optional[dict[str, str]] = None,
        json_body: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> tuple[Optional[httpx.Response], int, list[str], bool]:
        """Execute bounded retries within deadline.

        Returns (response_or_None, attempts, failure_reasons, saw_uncertain_failure).
        """
        if path.startswith("/admin"):
            raise ValueError("Runtime agent is forbidden from calling /admin/* endpoints.")

        max_attempts = max(1, self._settings.tool_max_retries + 1)
        reasons: list[str] = []
        saw_uncertain = False
        url = f"{self._base_url}{path}"

        for attempt in range(1, max_attempts + 1):
            budget = ctx.remaining_non_commit_s() if reserve_commit_budget else ctx.remaining_s()
            if budget <= 0.05:
                reasons.append("deadline_exhausted")
                ctx.record(
                    "tool_deadline_exhausted",
                    stage=stage,
                    outcome="deadline_exhausted",
                    metadata={"path": path, "attempt": attempt, "remaining_s": round(ctx.remaining_s(), 3)},
                )
                return None, attempt - 1, reasons, saw_uncertain

            ctx.record(
                "tool_operation_started",
                stage=stage,
                outcome="started",
                metadata={"method": method, "path": path, "attempt": attempt},
            )
            try:
                async with asyncio.timeout(budget):
                    resp = await self._http.request(
                        method, url, params=params, json=json_body, headers=headers,
                        timeout=self._clamped_timeout(budget),
                    )
            except (TimeoutError, httpx.TimeoutException, httpx.TransportError) as exc:
                saw_uncertain = True
                reason = f"{type(exc).__name__}"
                reasons.append(reason)
                ctx.record(
                    "tool_attempt_failed",
                    stage=stage,
                    outcome="transient_error",
                    metadata={"path": path, "attempt": attempt, "error": reason},
                )
                if attempt < max_attempts:
                    post_budget = (
                        ctx.remaining_non_commit_s() if reserve_commit_budget else ctx.remaining_s()
                    )
                    if post_budget > 0.2:
                        delay = self._compute_backoff(attempt, post_budget)
                        ctx.record(
                            "retry_scheduled",
                            stage=stage,
                            outcome="retrying",
                            metadata={"path": path, "attempt": attempt, "delay_s": round(delay, 3)},
                        )
                        await self._sleep(delay)
                        continue
                return None, attempt, reasons, True

            if resp.status_code == 503:
                payload = self._safe_json(resp)
                fail_reason = (
                    payload.get("reason", "service_unavailable")
                    if isinstance(payload, dict)
                    else "service_unavailable"
                )
                reasons.append(f"503:{fail_reason}")
                if fail_reason != "failed_before_commit":
                    saw_uncertain = True
                ctx.record(
                    "tool_attempt_failed",
                    stage=stage,
                    outcome="http_503",
                    metadata={"path": path, "attempt": attempt, "reason": fail_reason},
                )
                if attempt < max_attempts:
                    post_budget = (
                        ctx.remaining_non_commit_s() if reserve_commit_budget else ctx.remaining_s()
                    )
                    if post_budget > 0.2:
                        delay = self._compute_backoff(attempt, post_budget)
                        ctx.record(
                            "retry_scheduled",
                            stage=stage,
                            outcome="retrying",
                            metadata={"path": path, "attempt": attempt, "delay_s": round(delay, 3)},
                        )
                        await self._sleep(delay)
                        continue
                return resp, attempt, reasons, saw_uncertain

            return resp, attempt, reasons, saw_uncertain

        return None, max_attempts, reasons, saw_uncertain

    async def customer_lookup(
        self,
        ctx: RequestContext,
        *,
        phone: Optional[str] = None,
        reg_number: Optional[str] = None,
        name: Optional[str] = None,
    ) -> LookupResult:
        params: dict[str, str] = {}
        if phone:
            params["phone"] = phone
        elif reg_number:
            params["reg_number"] = reg_number
        elif name:
            params["name"] = name
        else:
            return LookupResult(outcome=ActionOutcome.DEFINITIVELY_REJECTED, reason="missing_query")

        resp, attempts, reasons, _ = await self._request_with_retry(
            ctx,
            method="GET",
            path="/customer_lookup",
            stage="identity_lookup",
            reserve_commit_budget=True,
            params=params,
        )
        if resp is None or resp.status_code == 503:
            return LookupResult(
                outcome=ActionOutcome.TEMPORARILY_UNAVAILABLE,
                reason=reasons[-1] if reasons else "unavailable",
                attempts=attempts,
            )

        data = self._safe_json(resp)
        if resp.status_code == 200:
            try:
                if isinstance(data, dict) and isinstance(data.get("matches"), list):
                    for item in data["matches"]:
                        CustomerRecord.model_validate(item)
                else:
                    CustomerRecord.model_validate(data)
            except (ValueError, TypeError):
                ctx.record("tool_response_invalid", stage="identity_lookup", outcome="unavailable")
                return LookupResult(outcome=ActionOutcome.TEMPORARILY_UNAVAILABLE,
                                    reason="invalid_tool_response", attempts=attempts)
        elif resp.status_code >= 500:
            return LookupResult(outcome=ActionOutcome.TEMPORARILY_UNAVAILABLE,
                                reason="tool_server_error", attempts=attempts)
        if resp.status_code == 200 and isinstance(data, dict):
            if "matches" in data and isinstance(data["matches"], list):
                matches = [CustomerRecord.model_validate(m) for m in data["matches"]]
                ctx.record(
                    "tool_operation_completed",
                    stage="identity_lookup",
                    outcome="confirmed",
                    metadata={"query_type": next(iter(params)), "match_count": len(matches)},
                )
                return LookupResult(
                    outcome=ActionOutcome.CONFIRMED,
                    matches=matches,
                    attempts=attempts,
                )
            cust = CustomerRecord.model_validate(data)
            ctx.record(
                "tool_operation_completed",
                stage="identity_lookup",
                outcome="confirmed",
                metadata={"query_type": next(iter(params)), "customer_id": cust.customer_id},
            )
            return LookupResult(
                outcome=ActionOutcome.CONFIRMED,
                customer=cust,
                matches=[cust],
                attempts=attempts,
            )

        if resp.status_code == 404:
            ctx.record(
                "tool_operation_completed",
                stage="identity_lookup",
                outcome="not_found",
                metadata={"query_type": next(iter(params))},
            )
            return LookupResult(
                outcome=ActionOutcome.DEFINITIVELY_REJECTED,
                reason="not_found",
                attempts=attempts,
            )

        err_reason = data.get("reason", f"http_{resp.status_code}") if isinstance(data, dict) else f"http_{resp.status_code}"
        return LookupResult(
            outcome=ActionOutcome.DEFINITIVELY_REJECTED,
            reason=err_reason,
            attempts=attempts,
        )

    async def slot_availability(
        self,
        ctx: RequestContext,
        *,
        date_str: str,
        window: Optional[str] = None,
    ) -> SlotCheckResult:
        params: dict[str, str] = {"date": date_str}
        if window:
            params["window"] = window

        resp, attempts, reasons, _ = await self._request_with_retry(
            ctx,
            method="GET",
            path="/slot_availability",
            stage="slot_check",
            reserve_commit_budget=True,
            params=params,
        )
        if resp is None or resp.status_code == 503:
            return SlotCheckResult(
                outcome=ActionOutcome.TEMPORARILY_UNAVAILABLE,
                reason=reasons[-1] if reasons else "unavailable",
                attempts=attempts,
            )

        data = self._safe_json(resp)
        if resp.status_code == 200:
            try:
                records = [SlotAvailabilityRecord.model_validate(x) for x in (data if isinstance(data, list) else [data])]
                if any(s.date != date_str or (window and s.window != window) or not s.slot_id or s.remaining < 0 for s in records):
                    raise ValueError("Slot response does not match requested date/window")
            except (ValueError, TypeError):
                ctx.record("tool_response_invalid", stage="slot_check", outcome="unavailable")
                return SlotCheckResult(outcome=ActionOutcome.TEMPORARILY_UNAVAILABLE,
                                       reason="invalid_tool_response", attempts=attempts)
            if window and isinstance(data, dict):
                slot = SlotAvailabilityRecord.model_validate(data)
                ctx.record(
                    "tool_operation_completed",
                    stage="slot_check",
                    outcome="confirmed",
                    metadata={"slot_id": slot.slot_id, "available": slot.available, "remaining": slot.remaining},
                )
                return SlotCheckResult(
                    outcome=ActionOutcome.CONFIRMED,
                    slot=slot,
                    slots=[slot],
                    attempts=attempts,
                )
            if isinstance(data, list):
                slots = [SlotAvailabilityRecord.model_validate(x) for x in data]
                return SlotCheckResult(
                    outcome=ActionOutcome.CONFIRMED,
                    slots=slots,
                    attempts=attempts,
                )

        if resp.status_code == 404 and isinstance(data, dict):
            reason = data.get("reason", "no_slots")
            ctx.record(
                "tool_operation_completed",
                stage="slot_check",
                outcome="rejected",
                metadata={"date": date_str, "window": window, "reason": reason},
            )
            return SlotCheckResult(
                outcome=ActionOutcome.DEFINITIVELY_REJECTED,
                reason=reason,
                attempts=attempts,
            )

        err_reason = data.get("reason", f"http_{resp.status_code}") if isinstance(data, dict) else f"http_{resp.status_code}"
        return SlotCheckResult(
            outcome=ActionOutcome.TEMPORARILY_UNAVAILABLE,
            reason=err_reason,
            attempts=attempts,
        )

    async def create_ticket(
        self,
        ctx: RequestContext,
        *,
        customer_id: Optional[str],
        intent: str,
        slot_id: Optional[str],
        summary: str,
        escalate: bool,
        idempotency_key: str,
    ) -> CreateTicketResult:
        """Create exactly one ticket using an immutable payload for retries.

        Uses the full remaining request budget (commit reserve).
        """
        immutable_payload: dict[str, Any] = {
            "thread_id": ctx.thread_id,
            "customer_id": customer_id,
            "intent": intent,
            "slot_id": slot_id,
            "summary": summary,
            "escalate": escalate,
        }
        proposed_payload = immutable_payload.copy()
        try:
            if self._operation_store is not None:
                immutable_payload = await self._operation_store.claim_commit(idempotency_key, immutable_payload)
            else:
                immutable_payload = self._pending_commits.setdefault(idempotency_key, immutable_payload)
        except (OSError, sqlite3.Error):
            ctx.record("commit_journal_unavailable", stage="ticket_commit", outcome="unknown")
            return CreateTicketResult(outcome=ActionOutcome.COMMIT_OUTCOME_UNKNOWN, reason="commit_journal_unavailable")
        if immutable_payload != proposed_payload:
            # Replaying an old reservation after a new cancellation could create
            # that reservation for the first time. Without a query-only recovery
            # tool, changed requests require human reconciliation, not a POST.
            ctx.record("pending_commit_conflict", stage="ticket_commit", outcome="unknown",
                       metadata={"reason": "changed_request_while_commit_unresolved"})
            return CreateTicketResult(outcome=ActionOutcome.COMMIT_OUTCOME_UNKNOWN,
                                      reason="changed_request_while_commit_unresolved")
        headers = {"Idempotency-Key": idempotency_key}

        resp, attempts, reasons, saw_uncertain = await self._request_with_retry(
            ctx,
            method="POST",
            path="/create_ticket",
            stage="ticket_commit",
            reserve_commit_budget=False,
            json_body=immutable_payload,
            headers=headers,
        )

        if resp is None or resp.status_code == 503:
            # Only classify as TEMPORARILY_UNAVAILABLE if every failure explicitly reported failed_before_commit
            all_explicit_before = bool(reasons) and all(r == "503:failed_before_commit" for r in reasons)
            outcome = (
                ActionOutcome.TEMPORARILY_UNAVAILABLE
                if (all_explicit_before and not saw_uncertain)
                else ActionOutcome.COMMIT_OUTCOME_UNKNOWN
            )
            ctx.record(
                "commit_outcome_unknown" if outcome == ActionOutcome.COMMIT_OUTCOME_UNKNOWN else "ticket_commit_unavailable",
                stage="ticket_commit",
                outcome=outcome.value,
                metadata={"attempts": attempts, "reasons": reasons, "idempotency_key": idempotency_key},
            )
            return CreateTicketResult(
                outcome=outcome,
                reason=reasons[-1] if reasons else "unavailable",
                attempts=attempts,
            )

        data = self._safe_json(resp)
        if resp.status_code == 200:
            try:
                ack = TicketCreationAck.model_validate(data)
                if not ack.ticket_id or ack.status not in ("open", "booked") or (bool(ack.slot_id) != (ack.status == "booked")):
                    raise ValueError("Inconsistent ticket acknowledgement")
                if not ack.idempotent_replay and ack.slot_id != immutable_payload["slot_id"]:
                    raise ValueError("Acknowledgement does not match committed payload")
            except (ValueError, TypeError):
                ctx.record("tool_response_invalid", stage="ticket_commit", outcome="unknown")
                return CreateTicketResult(outcome=ActionOutcome.COMMIT_OUTCOME_UNKNOWN,
                                          reason="invalid_commit_acknowledgement", attempts=attempts)
            await self._finish_commit(idempotency_key)
            ctx.record(
                "ticket_creation_acknowledged",
                stage="ticket_commit",
                outcome="confirmed",
                metadata={
                    "ticket_id": ack.ticket_id,
                    "slot_id": ack.slot_id,
                    "status": ack.status,
                    "idempotent_replay": ack.idempotent_replay,
                    "attempts": attempts,
                },
            )
            return CreateTicketResult(
                outcome=ActionOutcome.CONFIRMED,
                ack=ack,
                attempts=attempts,
                replay_detected=ack.idempotent_replay,
            )

        if resp.status_code == 409:
            await self._finish_commit(idempotency_key)
            ctx.record(
                "ticket_creation_rejected",
                stage="ticket_commit",
                outcome="definitively_rejected",
                metadata={"reason": "slot_full", "slot_id": slot_id, "attempts": attempts},
            )
            return CreateTicketResult(
                outcome=ActionOutcome.DEFINITIVELY_REJECTED,
                reason="slot_full",
                attempts=attempts,
            )

        if resp.status_code >= 500 or saw_uncertain:
            return CreateTicketResult(outcome=ActionOutcome.COMMIT_OUTCOME_UNKNOWN,
                                      reason=f"http_{resp.status_code}", attempts=attempts)
        await self._finish_commit(idempotency_key)
        err = data.get("error", f"http_{resp.status_code}") if isinstance(data, dict) else f"http_{resp.status_code}"
        ctx.record(
            "ticket_creation_rejected",
            stage="ticket_commit",
            outcome="definitively_rejected",
            metadata={"reason": err, "attempts": attempts},
        )
        return CreateTicketResult(
            outcome=ActionOutcome.DEFINITIVELY_REJECTED,
            reason=str(err),
            attempts=attempts,
        )

    async def _finish_commit(self, operation_key: str) -> None:
        self._pending_commits.pop(operation_key, None)
        if self._operation_store is not None:
            try:
                await self._operation_store.finish_commit(operation_key)
            except (OSError, sqlite3.Error) as exc:
                # An acknowledged tool result remains authoritative even if journal cleanup fails.
                logging.getLogger(__name__).error("commit_journal_cleanup_failed error_type=%s", type(exc).__name__)

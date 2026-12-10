"""Persistent UTC-calendar-day provider-attempt budget and per-attempt lifecycle ledger."""
import asyncio
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any, Optional
import uuid
import logging
from agent.flight_recorder import classify_storage_error, format_persistence_diagnostic

from agent.llm.types import LLMErrorCategory, LLMProviderError

PUBLIC_BUDGET = ContextVar("public_budget", default=None)
ATTEMPT_LEDGER = ContextVar("provider_attempt_ledger", default=None)
ATTEMPT_COUNTER = ContextVar("provider_attempt_counter", default=None)


def _log_ledger_failure(stage, exc):
    counter = ATTEMPT_COUNTER.get()
    ctx = counter.get("ctx") if isinstance(counter, dict) else None
    logging.getLogger(__name__).error(format_persistence_diagnostic(
        event="provider_attempt_ledger_update_failed", correlation_id=getattr(ctx, "trace_id", ""),
        thread_id=getattr(ctx, "thread_id", ""), stage=stage, error_category=classify_storage_error(exc)))

_ATTEMPTS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS inference_budget (
    day TEXT PRIMARY KEY,
    attempts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_attempts (
    attempt_id TEXT PRIMARY KEY,
    correlation_id TEXT NOT NULL,
    thread_id TEXT,
    purpose TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    admitted_at_utc TEXT NOT NULL,
    started_at_utc TEXT,
    completed_at_utc TEXT,
    lifecycle_state TEXT NOT NULL,
    outcome TEXT,
    http_status INTEGER,
    error_category TEXT,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    reasoning_tokens INTEGER,
    usage_available INTEGER NOT NULL DEFAULT 0
);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect_ledger(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.executescript(_ATTEMPTS_SCHEMA_SQL)
        return conn
    except BaseException:
        conn.close()
        raise


class AttemptLedger:
    """Durable SQLite provider-attempt lifecycle ledger (no daily cap enforcement)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def reserve_attempt(
        self,
        *,
        attempt_id: str,
        correlation_id: str,
        thread_id: str,
        purpose: str,
        provider: str,
        model: str,
    ) -> None:
        now = _utc_now()
        with closing(_connect_ledger(self.path)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO provider_attempts (
                    attempt_id, correlation_id, thread_id, purpose, provider, model,
                    admitted_at_utc, lifecycle_state, usage_available
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'budget_consumed_not_started', 0)
                """,
                (attempt_id, correlation_id, thread_id, purpose, provider, model, now),
            )
            conn.commit()

    def mark_outbound_started(self, attempt_id: str) -> None:
        now = _utc_now()
        with closing(_connect_ledger(self.path)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                UPDATE provider_attempts
                SET lifecycle_state='outbound_started', started_at_utc=?
                WHERE attempt_id=?
                """,
                (now, attempt_id),
            )
            conn.commit()

    def mark_response_acknowledged(
        self,
        attempt_id: str,
        *,
        http_status: Optional[int] = None,
        outcome: Optional[str] = None,
        error_category: Optional[str] = None,
        prompt_tokens: Optional[int] = None,
        completion_tokens: Optional[int] = None,
        reasoning_tokens: Optional[int] = None,
        usage_available: bool = False,
    ) -> None:
        now = _utc_now()
        with closing(_connect_ledger(self.path)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                UPDATE provider_attempts
                SET lifecycle_state='response_acknowledged',
                    completed_at_utc=?,
                    http_status=COALESCE(?, http_status),
                    outcome=COALESCE(?, outcome),
                    error_category=?,
                    prompt_tokens=?,
                    completion_tokens=?,
                    reasoning_tokens=?,
                    usage_available=?
                WHERE attempt_id=?
                """,
                (
                    now,
                    http_status,
                    outcome,
                    error_category,
                    prompt_tokens if usage_available else None,
                    completion_tokens if usage_available else None,
                    reasoning_tokens if usage_available else None,
                    1 if usage_available else 0,
                    attempt_id,
                ),
            )
            conn.commit()

    def mark_completed_unknown(self, attempt_id: str, *, error_category: str) -> None:
        now = _utc_now()
        with closing(_connect_ledger(self.path)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                UPDATE provider_attempts
                SET lifecycle_state='completed_unknown',
                    completed_at_utc=?,
                    outcome='unknown',
                    error_category=?,
                    prompt_tokens=NULL,
                    completion_tokens=NULL,
                    reasoning_tokens=NULL,
                    usage_available=0
                WHERE attempt_id=?
                """,
                (now, error_category, attempt_id),
            )
            conn.commit()

    def list_attempts(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with closing(_connect_ledger(self.path)) as conn:
            rows = conn.execute(
                "SELECT * FROM provider_attempts ORDER BY admitted_at_utc ASC, rowid ASC"
            ).fetchall()
            return [dict(r) for r in rows]


class PublicInferenceBudget(AttemptLedger):
    def __init__(self, path, cap: int, reserve: int = 0, day_fn=None):
        super().__init__(path)
        self.cap, self.reserve = cap, reserve
        self.day_fn = day_fn or (lambda: datetime.now(timezone.utc).date().isoformat())

    def consume(
        self,
        reviewer: bool = False,
        *,
        attempt_id: Optional[str] = None,
        correlation_id: str = "",
        thread_id: str = "",
        purpose: str = "primary",
        provider: str = "unknown",
        model: str = "unknown",
    ):
        aid = attempt_id or uuid.uuid4().hex[:16]
        now = _utc_now()
        with closing(_connect_ledger(self.path)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            day = self.day_fn()
            row = conn.execute("SELECT attempts FROM inference_budget WHERE day=?", (day,)).fetchone()
            used = row[0] if row else 0
            limit = self.cap if reviewer else max(0, self.cap - self.reserve)
            if used >= limit:
                conn.rollback()
                raise LLMProviderError(
                    LLMErrorCategory.PUBLIC_BUDGET_EXHAUSTED,
                    "Revora public daily attempt budget exhausted; Safe Mode active.",
                )
            conn.execute(
                "INSERT INTO inference_budget VALUES (?,1) ON CONFLICT(day) DO UPDATE SET attempts=attempts+1",
                (day,),
            )
            conn.execute(
                """
                INSERT INTO provider_attempts (
                    attempt_id, correlation_id, thread_id, purpose, provider, model,
                    admitted_at_utc, lifecycle_state, usage_available
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'budget_consumed_not_started', 0)
                """,
                (aid, correlation_id, thread_id, purpose, provider, model, now),
            )
            conn.commit()
        return aid


@contextmanager
def public_budget_scope(ledger, reviewer=False):
    token = PUBLIC_BUDGET.set((ledger, reviewer))
    try:
        yield
    finally:
        PUBLIC_BUDGET.reset(token)


@contextmanager
def attempt_ledger_scope(ledger: AttemptLedger):
    token = ATTEMPT_LEDGER.set(ledger)
    try:
        yield
    finally:
        ATTEMPT_LEDGER.reset(token)


async def finalize_attempt_record(
    attempt_id: Optional[str],
    *,
    outcome: str,
    http_status: Optional[int] = None,
    error_category: Optional[str] = None,
    prompt_tokens: Optional[int] = None,
    completion_tokens: Optional[int] = None,
    reasoning_tokens: Optional[int] = None,
    usage_available: bool = False,
) -> None:
    if not attempt_id:
        return
    scope = PUBLIC_BUDGET.get()
    ledger: Optional[AttemptLedger] = scope[0] if scope else ATTEMPT_LEDGER.get()
    if ledger is None:
        return
    try:
        await asyncio.to_thread(
            ledger.mark_response_acknowledged,
            attempt_id,
            http_status=http_status,
            outcome=outcome,
            error_category=error_category,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            usage_available=usage_available,
        )
    except (sqlite3.Error, OSError) as exc:
        _log_ledger_failure("usage_finalize", exc)


async def provider_post(
    client,
    *args,
    attempt_purpose: Optional[str] = None,
    attempt_provider: Optional[str] = None,
    attempt_model: Optional[str] = None,
    **kwargs,
):
    counter = ATTEMPT_COUNTER.get()
    ctx = counter.get("ctx") if isinstance(counter, dict) else None
    stage = str(counter.get("stage", "semantic_extraction")) if isinstance(counter, dict) else "semantic_extraction"
    purpose = attempt_purpose or (str(counter.get("purpose", "primary")) if isinstance(counter, dict) else "primary")
    provider = attempt_provider or (str(counter.get("provider", "unknown")) if isinstance(counter, dict) else "unknown")
    model = attempt_model or (str(counter.get("model", "unknown")) if isinstance(counter, dict) else "unknown")
    correlation_id = getattr(ctx, "trace_id", "") if ctx is not None else ""
    thread_id = getattr(ctx, "thread_id", "") if ctx is not None else ""

    attempt_id = uuid.uuid4().hex[:16]
    if isinstance(counter, dict):
        counter["last_attempt_id"] = attempt_id

    scope = PUBLIC_BUDGET.get()
    ledger: Optional[AttemptLedger] = None
    if scope:
        ledger = scope[0]
        try:
            await asyncio.to_thread(
                ledger.consume,
                scope[1],
                attempt_id=attempt_id,
                correlation_id=correlation_id,
                thread_id=thread_id,
                purpose=purpose,
                provider=provider,
                model=model,
            )
        except (sqlite3.Error, OSError) as exc:
            raise LLMProviderError(
                LLMErrorCategory.PUBLIC_BUDGET_EXHAUSTED,
                "Revora attempt ledger unavailable; inference blocked safely.",
            ) from exc
    else:
        ledger = ATTEMPT_LEDGER.get()
        if ledger is not None:
            try:
                await asyncio.to_thread(
                    ledger.reserve_attempt,
                    attempt_id=attempt_id,
                    correlation_id=correlation_id,
                    thread_id=thread_id,
                    purpose=purpose,
                    provider=provider,
                    model=model,
                )
            except (sqlite3.Error, OSError) as exc:
                _log_ledger_failure("attempt_reservation", exc)

    if ledger is not None:
        try:
            await asyncio.to_thread(ledger.mark_outbound_started, attempt_id)
        except (sqlite3.Error, OSError) as exc:
            _log_ledger_failure("outbound_admission", exc)
            if scope:
                raise LLMProviderError(LLMErrorCategory.PUBLIC_BUDGET_EXHAUSTED,
                    "Revora attempt ledger unavailable; outbound inference blocked safely.") from exc

    if isinstance(counter, dict):
        counter["calls"] += 1
        counter["ctx"].record(
            "provider_http_attempt_started",
            stage=stage,
            outcome="started",
            metadata={
                "attempt_id": attempt_id,
                "correlation_id": correlation_id,
                "purpose": purpose,
                "provider": provider,
                "model": model,
            },
        )
    # Consumption precedes network I/O, including timeouts and compatibility fallbacks.
    try:
        resp = await client.post(*args, **kwargs)
    except BaseException as exc:
        if ledger is not None:
            err_cat = "timeout" if isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or "Timeout" in type(exc).__name__ else type(exc).__name__
            try:
                await asyncio.to_thread(ledger.mark_completed_unknown, attempt_id, error_category=err_cat)
            except (sqlite3.Error, OSError) as ledger_exc:
                _log_ledger_failure("unknown_completion", ledger_exc)
        raise

    if ledger is not None:
        try:
            await asyncio.to_thread(
                ledger.mark_response_acknowledged,
                attempt_id,
                http_status=resp.status_code,
                outcome="succeeded" if resp.status_code == 200 else "failed",
                error_category=None if resp.status_code == 200 else f"http_{resp.status_code}",
                usage_available=False,
            )
        except (sqlite3.Error, OSError) as exc:
            _log_ledger_failure("response_acknowledgement", exc)
    return resp

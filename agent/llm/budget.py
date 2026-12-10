"""Persistent global UTC-calendar-day provider-attempt budget for public deployments."""
import asyncio
import sqlite3
from contextlib import contextmanager, closing
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

from agent.llm.types import LLMErrorCategory, LLMProviderError

PUBLIC_BUDGET = ContextVar("public_budget", default=None)
ATTEMPT_COUNTER = ContextVar("provider_attempt_counter", default=None)


class PublicInferenceBudget:
    def __init__(self, path, cap: int, reserve: int = 0, day_fn=None):
        self.path = Path(path)
        self.cap, self.reserve = cap, reserve
        self.day_fn = day_fn or (lambda: datetime.now(timezone.utc).date().isoformat())

    def consume(self, reviewer=False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5)) as conn:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("CREATE TABLE IF NOT EXISTS inference_budget (day TEXT PRIMARY KEY, attempts INTEGER NOT NULL)")
            conn.execute("BEGIN IMMEDIATE")
            day = self.day_fn()
            row = conn.execute("SELECT attempts FROM inference_budget WHERE day=?", (day,)).fetchone()
            used = row[0] if row else 0
            limit = self.cap if reviewer else max(0, self.cap - self.reserve)
            if used >= limit:
                conn.rollback()
                raise LLMProviderError(LLMErrorCategory.PUBLIC_BUDGET_EXHAUSTED,
                                       "Revora public daily attempt budget exhausted; Safe Mode active.")
            conn.execute("INSERT INTO inference_budget VALUES (?,1) ON CONFLICT(day) DO UPDATE SET attempts=attempts+1", (day,))
            conn.commit()


@contextmanager
def public_budget_scope(ledger, reviewer=False):
    token = PUBLIC_BUDGET.set((ledger, reviewer))
    try:
        yield
    finally:
        PUBLIC_BUDGET.reset(token)


async def provider_post(client, *args, **kwargs):
    scope = PUBLIC_BUDGET.get()
    if scope:
        await asyncio.to_thread(scope[0].consume, scope[1])
    counter = ATTEMPT_COUNTER.get()
    if counter is not None:
        counter["calls"] += 1
        counter["ctx"].record("provider_http_attempt_started", stage=counter["stage"], outcome="started")
    # Consumption precedes network I/O, including timeouts and compatibility fallbacks.
    return await client.post(*args, **kwargs)

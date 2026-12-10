"""Revora Flight Recorder — structured, secret-free request telemetry."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from typing import Any, Optional, Protocol
from agent.models import EvidenceItem, FlightEvent

_SENSITIVE_KEYS = frozenset(
    {"api_key", "llm_api_key", "authorization", "x-api-key", "token", "secret", "password", "credential_scope"}
)


def sanitize_metadata(data: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Strip any sensitive keys from metadata before recording."""
    if not data:
        return {}
    cleaned: dict[str, Any] = {}
    for k, v in data.items():
        if k.lower() in _SENSITIVE_KEYS:
            cleaned[k] = "[REDACTED]"
        elif isinstance(v, dict):
            cleaned[k] = sanitize_metadata(v)
        else:
            cleaned[k] = v
    return cleaned


def classify_storage_error(exc: BaseException) -> str:
    """Classify storage / persistence exceptions cleanly without leaking raw message content."""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "storage_timeout"
    msg = str(exc).lower()
    name = type(exc).__name__
    if "locked" in msg or "busy" in msg:
        return "database_locked"
    if "disk i/o" in msg or "readonly" in msg or "unable to open" in msg:
        return "database_unavailable"
    if "sqlite" in type(exc).__module__.lower() or "OperationalError" in name or "DatabaseError" in name:
        return "transaction_error"
    if isinstance(exc, (ValueError, TypeError)):
        return "serialization_error"
    if isinstance(exc, OSError):
        return "filesystem_error"
    return f"unexpected_{name}"


def format_persistence_diagnostic(
    *,
    event: str,
    correlation_id: str,
    thread_id: str,
    stage: str,
    error_category: str,
    outcome: str = "failed",
) -> str:
    """Emit structured, secret-free JSON diagnostics for persistence / retrieval failures."""
    return json.dumps(
        {
            "event": event,
            "correlation_id": correlation_id,
            "thread_id": thread_id,
            "stage": stage,
            "error_category": error_category,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "outcome": outcome,
        },
        ensure_ascii=False,
    )


class TraceSink(Protocol):
    """Persistence interface for Flight Recorder traces (future SQLite cockpit store in M5)."""

    async def save_trace(
        self,
        trace_id: str,
        thread_id: str,
        events: list[FlightEvent],
        evidence: list[EvidenceItem],
    ) -> None: ...


class NullTraceSink:
    """Default no-op trace sink for stateless M1 execution."""

    async def save_trace(
        self,
        trace_id: str,
        thread_id: str,
        events: list[FlightEvent],
        evidence: list[EvidenceItem],
    ) -> None:
        return None


class InMemoryTraceSink:
    """Thread-safe/async-safe in-memory trace store for testing and inspection."""

    def __init__(self) -> None:
        self.traces: dict[str, dict[str, Any]] = {}

    async def save_trace(
        self,
        trace_id: str,
        thread_id: str,
        events: list[FlightEvent],
        evidence: list[EvidenceItem],
    ) -> None:
        self.traces[trace_id] = {
            "trace_id": trace_id,
            "thread_id": thread_id,
            "events": list(events),
            "evidence": list(evidence),
        }


class JsonlExecutionReceiptSink:
    """Append-only durable execution receipt sink separated from mutable cockpit UI retention."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _append_sync(
        self,
        trace_id: str,
        thread_id: str,
        events: list[FlightEvent],
        evidence: list[EvidenceItem],
    ) -> None:
        summary: dict[str, Any] = {}
        for ev in reversed(events):
            if ev.event_type in ("final_response_validated", "request_deadline_exhausted") and ev.metadata:
                summary = dict(ev.metadata)
                break
        record = {
            "schema_version": "rc4.1",
            "trace_id": trace_id,
            "thread_id": thread_id,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "summary": sanitize_metadata(summary),
            "events": [e.model_dump(mode="json") for e in events],
            "evidence": [ev.model_dump(mode="json") for ev in evidence],
        }
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()

    async def save_trace(
        self,
        trace_id: str,
        thread_id: str,
        events: list[FlightEvent],
        evidence: list[EvidenceItem],
    ) -> None:
        await asyncio.to_thread(self._append_sync, trace_id, thread_id, list(events), list(evidence))


def load_execution_receipts(path: str | Path) -> list[dict[str, Any]]:
    """Read persisted execution receipts from JSONL (newest or full list), tolerating absent file."""
    p = Path(path)
    if not p.exists():
        return []
    out: list[dict[str, Any]] = []
    # A concurrent append may end in a partial UTF-8/JSON record. Only newline-
    # terminated records are published; malformed complete records still fail.
    for raw_line in p.read_bytes().split(b"\n")[:-1]:
        s = raw_line.strip()
        if not s:
            continue
        out.append(json.loads(s))
    return out


def latest_receipts_by_thread(path: str | Path) -> dict[str, dict[str, Any]]:
    """Map thread_id -> most recent durable execution receipt record."""
    latest: dict[str, dict[str, Any]] = {}
    for rec in load_execution_receipts(path):
        tid = rec.get("thread_id")
        if tid:
            latest[str(tid)] = rec
    return latest


class FlightRecorder:
    """Collects ordered, monotonic-timestamped structured events per request."""

    def __init__(self, trace_id: str, thread_id: str) -> None:
        self.trace_id = trace_id
        self.thread_id = thread_id
        self.events: list[FlightEvent] = []
        self.evidence: list[EvidenceItem] = []

    def record(
        self,
        *,
        event_type: str,
        elapsed_ms: float,
        stage: str,
        outcome: str,
        metadata: Optional[dict[str, Any]] = None,
        evidence_ref: Optional[str] = None,
        rule_id: Optional[str] = None,
    ) -> FlightEvent:
        ev = FlightEvent(
            trace_id=self.trace_id,
            thread_id=self.thread_id,
            event_type=event_type,
            elapsed_ms=round(elapsed_ms, 2),
            stage=stage,
            outcome=outcome,
            metadata=sanitize_metadata(metadata),
            evidence_ref=evidence_ref,
            rule_id=rule_id,
        )
        self.events.append(ev)
        return ev

    def add_evidence(self, item: EvidenceItem) -> None:
        self.evidence.append(item)

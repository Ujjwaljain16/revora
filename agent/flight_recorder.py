"""Revora Flight Recorder — structured, secret-free request telemetry."""
from __future__ import annotations

from typing import Any, Optional, Protocol
from agent.models import EvidenceItem, FlightEvent

_SENSITIVE_KEYS = frozenset(
    {"api_key", "llm_api_key", "authorization", "x-api-key", "token", "secret", "password"}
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

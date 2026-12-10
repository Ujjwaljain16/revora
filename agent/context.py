"""Request-scoped monotonic deadline and trace context."""
from __future__ import annotations

import time
import uuid
from typing import Any, Callable, Optional

from agent.flight_recorder import FlightRecorder
from agent.models import EvidenceItem


class RequestContext:
    """Holds monotonic request deadline, commit reserve, and FlightRecorder."""

    def __init__(
        self,
        *,
        thread_id: str,
        dealership: str,
        deadline_s: float = 108.0,
        commit_reserve_s: float = 18.0,
        clock: Callable[[], float] = time.monotonic,
        trace_id: Optional[str] = None,
        started_at: Optional[float] = None,
    ) -> None:
        self.trace_id = trace_id or uuid.uuid4().hex[:16]
        self.thread_id = thread_id
        self.dealership = dealership
        self._clock = clock
        self.started_monotonic = clock() if started_at is None else started_at
        self.deadline_s = max(0.0, deadline_s)
        self.commit_reserve_s = max(0.0, min(commit_reserve_s, self.deadline_s))
        self.deadline_monotonic = self.started_monotonic + self.deadline_s
        self.recorder = FlightRecorder(trace_id=self.trace_id, thread_id=thread_id)

    def elapsed_ms(self) -> float:
        return max(0.0, (self._clock() - self.started_monotonic) * 1000.0)

    def remaining_s(self) -> float:
        return max(0.0, self.deadline_monotonic - self._clock())

    def remaining_non_commit_s(self) -> float:
        """Budget available for lookups/inference while preserving commit_reserve_s."""
        return max(0.0, self.remaining_s() - self.commit_reserve_s)

    def remaining_for_llm_s(self, *, reserve_for_slot_check_s: float = 8.0) -> float:
        """Budget available for LLM inference while preserving both commit & slot-check reserves."""
        return max(0.0, self.remaining_non_commit_s() - max(0.0, reserve_for_slot_check_s))

    def is_expired(self) -> bool:
        return self.remaining_s() <= 0.0

    def record(
        self,
        event_type: str,
        stage: str,
        outcome: str,
        metadata: Optional[dict[str, Any]] = None,
        evidence_ref: Optional[str] = None,
        rule_id: Optional[str] = None,
    ) -> None:
        self.recorder.record(
            event_type=event_type,
            elapsed_ms=self.elapsed_ms(),
            stage=stage,
            outcome=outcome,
            metadata=metadata,
            evidence_ref=evidence_ref,
            rule_id=rule_id,
        )

    def add_evidence(self, item: EvidenceItem) -> None:
        self.recorder.add_evidence(item)

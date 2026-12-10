"""Minimal stable Cockpit integration contract derived deterministically from ProcessArtifacts."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from agent.deterministic.temporal import recover_booking_slot_candidates
from agent.models import (
    ActionOutcome,
    BookingStatusType,
    EvidenceItem,
    FlightEvent,
    IdentityState,
    MessageInput,
    ProcessArtifacts,
    SalesInterestType,
    ThreadInput,
    TicketOutput,
)

RecommendedActionType = Literal[
    "escalate_immediately",
    "resolve_safe_mode_review",
    "resolve_identity_or_slot_ambiguity",
    "suggest_alternate_slot",
    "confirm_booking_and_prep_bay",
    "follow_up_sales_opportunity",
    "complete_service_inquiry",
]


class CockpitCustomerView(BaseModel):
    customer_id: Optional[str] = None
    display_name: Optional[str] = None
    identity_state: IdentityState
    vehicle_model: Optional[str] = None
    vehicle_reg_number: Optional[str] = None


class CockpitBookingView(BaseModel):
    status: BookingStatusType
    slot_id: Optional[str] = None
    ticket_id: Optional[str] = None
    requested_date: Optional[str] = None
    requested_window: Optional[str] = None
    commit_outcome: ActionOutcome
    confirmed_date: Optional[str] = None
    confirmed_window: Optional[str] = None
    pending_change: bool = False
    requires_revalidation: bool = False
    authority_notice: str = "Acknowledged at processing; mock reservations are volatile and require revalidation before acting."


class CockpitSalesOpportunityView(BaseModel):
    is_lead: bool
    interest: SalesInterestType
    evidence_quotes: list[str] = Field(default_factory=list)


class CockpitUsageTelemetryView(BaseModel):
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: Optional[int] = None
    usage_available: bool = True
    tool_calls_recorded: int = 0


class CockpitSafeModeView(BaseModel):
    active: bool
    reason: Optional[str] = None
    degraded_escalation_applied: bool = False


class CockpitObservedSlotMention(BaseModel):
    msg_id: str
    speaker: Literal["customer", "dealer"]
    expression: str
    resolved_date: str
    window: Optional[str] = None
    role: str


class CockpitThreadSnapshot(BaseModel):
    """Stable advisor-facing view contract without mutating official TicketOutput."""

    contract_version: str = "1.0"
    thread_id: str
    dealership: str
    messages: list[MessageInput]
    official_ticket: TicketOutput
    customer: CockpitCustomerView
    supporting_evidence: list[EvidenceItem] = Field(default_factory=list)
    contradicting_evidence: list[EvidenceItem] = Field(default_factory=list)
    recommended_action: RecommendedActionType
    recommended_action_summary: str
    booking_outcome: CockpitBookingView
    sales_opportunity: CockpitSalesOpportunityView
    human_review_reasons: list[str] = Field(default_factory=list)
    observed_slot_mentions: list[CockpitObservedSlotMention] = Field(default_factory=list)
    flight_recorder_events: list[FlightEvent] = Field(default_factory=list)
    usage_telemetry: CockpitUsageTelemetryView
    safe_mode: CockpitSafeModeView


def build_cockpit_snapshot(thread: ThreadInput, artifacts: ProcessArtifacts) -> CockpitThreadSnapshot:
    """Project ThreadInput + ProcessArtifacts deterministically into CockpitThreadSnapshot.

    Only exposes slot history genuinely observed by temporal recovery — never fabricates
    turn-by-turn nested LLM revision trees.
    """
    t = artifacts.ticket
    supporting = [e for e in artifacts.evidence if e.stance == "supporting"]
    contradicting = [e for e in artifacts.evidence if e.stance == "contradicting"]

    review_reasons: list[str] = []
    if artifacts.pending_reservation_change:
        review_reasons.append("reservation:pending_change_or_unknown_details")
    if artifacts.safe_mode_reason:
        review_reasons.append(f"safe_mode:{artifacts.safe_mode_reason}")
    if artifacts.identity_state in (IdentityState.AMBIGUOUS, IdentityState.CONFLICTING, IdentityState.LOOKUP_UNAVAILABLE):
        review_reasons.append(f"identity:{artifacts.identity_state.value}")
    for ev in artifacts.events:
        if ev.event_type == "slot_request_resolved" and ev.outcome not in ("resolved", "deadline_only"):
            review_reasons.append(f"slot:{ev.outcome}")
        if ev.event_type == "slotguard_contradiction_detected":
            review_reasons.append(f"slotguard:{','.join(ev.metadata.get('contradictions', []))}")
    if artifacts.commit_outcome != ActionOutcome.CONFIRMED:
        review_reasons.append(f"commit:{artifacts.commit_outcome.value}")

    if t.escalation.escalate:
        action: RecommendedActionType = "escalate_immediately"
        esc_human = {
            "legal_threat": "legal or consumer-court threat",
            "safety_risk": "vehicle safety risk",
            "angry": "severe customer anger",
        }.get(t.escalation.reason, t.escalation.reason)
        summary = f"Escalate immediately to service manager — {esc_human}."
    elif artifacts.safe_mode_reason is not None:
        action = "resolve_safe_mode_review"
        summary = "AI model unavailable; verify customer request manually from conversation."
    elif t.needs_human:
        action = "resolve_identity_or_slot_ambiguity"
        summary = "Confirm customer/vehicle/slot details before committing bay capacity."
    elif t.booking.status == "awaiting_customer":
        action = "suggest_alternate_slot"
        summary = "Requested slot is full or unavailable; offer alternate slot and await confirmation."
    elif t.booking.status == "booked":
        action = "confirm_booking_and_prep_bay"
        summary = f"Booking confirmed ({t.booking.slot_id}); notify customer and prepare service bay."
    elif t.sales_lead.is_lead:
        action = "follow_up_sales_opportunity"
        summary = f"Route verified sales opportunity ({t.sales_lead.interest}) after handling service query."
    else:
        action = "complete_service_inquiry"
        summary = f"Handle {t.intent.replace('_', ' ')} request and update customer."

    rec = recover_booking_slot_candidates(thread.messages, now_iso=thread.now)
    mentions = [
        CockpitObservedSlotMention(
            msg_id=c.msg_id,
            speaker=c.speaker,
            expression=c.expression,
            resolved_date=c.resolved_date.isoformat(),
            window=c.window,
            role=c.role,
        )
        for c in rec.candidates
    ]

    tool_calls = sum(1 for e in artifacts.events if e.event_type == "tool_operation_started")
    degraded_esc = any(
        e.rule_id and e.rule_id.startswith("RULE_DEGRADED_") for e in artifacts.events
    )
    sanitized_events = [
        ev.model_copy(
            update={"metadata": {k: v for k, v in ev.metadata.items() if k != "credential_scope"}}
        )
        for ev in artifacts.events
    ]

    return CockpitThreadSnapshot(
        thread_id=thread.thread_id,
        dealership=thread.dealership,
        messages=thread.messages,
        official_ticket=t,
        customer=CockpitCustomerView(
            customer_id=t.customer_id,
            display_name=artifacts.customer_name,
            identity_state=artifacts.identity_state,
            vehicle_model=t.vehicle.model,
            vehicle_reg_number=t.vehicle.reg_number,
        ),
        supporting_evidence=supporting,
        contradicting_evidence=contradicting,
        recommended_action=action,
        recommended_action_summary=summary,
        booking_outcome=CockpitBookingView(
            status=t.booking.status,
            slot_id=t.booking.slot_id,
            ticket_id=t.booking.ticket_id,
            requested_date=t.requested_slot.date if t.requested_slot else None,
            requested_window=t.requested_slot.window if t.requested_slot else None,
            commit_outcome=artifacts.commit_outcome,
            confirmed_date=artifacts.confirmed_reservation.date if artifacts.confirmed_reservation else None,
            confirmed_window=artifacts.confirmed_reservation.window if artifacts.confirmed_reservation else None,
            pending_change=artifacts.pending_reservation_change,
        ),
        sales_opportunity=CockpitSalesOpportunityView(
            is_lead=t.sales_lead.is_lead,
            interest=t.sales_lead.interest,
            evidence_quotes=t.sales_lead.evidence,
        ),
        human_review_reasons=list(dict.fromkeys(review_reasons)),
        observed_slot_mentions=mentions,
        flight_recorder_events=sanitized_events,
        usage_telemetry=CockpitUsageTelemetryView(
            llm_calls=t.usage.llm_calls,
            prompt_tokens=t.usage.prompt_tokens,
            completion_tokens=t.usage.completion_tokens,
            reasoning_tokens=artifacts.raw_proposal.reasoning_tokens if artifacts.raw_proposal else None,
            usage_available=artifacts.raw_proposal.usage_available if artifacts.raw_proposal else True,
            tool_calls_recorded=tool_calls,
        ),
        safe_mode=CockpitSafeModeView(
            active=artifacts.safe_mode_reason is not None,
            reason=artifacts.safe_mode_reason,
            degraded_escalation_applied=degraded_esc,
        ),
    )

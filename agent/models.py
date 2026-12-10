"""Explicit domain models for Revora M1 foundation."""
from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


# --- Official Input / Output Contract Mirrors (strictly aligned with schema/*.json) ---

IntentType = Literal[
    "service_booking",
    "reschedule",
    "cancel",
    "pickup_drop",
    "complaint",
    "insurance_renewal",
    "payment_query",
    "status_query",
    "other",
]

IssueCategoryType = Literal[
    "periodic_service",
    "brakes",
    "ac",
    "engine",
    "electrical",
    "battery",
    "tyres",
    "body_paint",
    "noise_vibration",
    "other",
    "none",
]

UrgencyType = Literal["low", "medium", "high"]
MoodType = Literal["positive", "neutral", "frustrated", "angry"]
BookingStatusType = Literal["booked", "awaiting_customer", "not_needed"]
EscalationReasonType = Literal["angry", "legal_threat", "safety_risk", "none"]
SalesInterestType = Literal["new_car", "exchange", "accessories", "extended_warranty", "none"]


class MessageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    channel: Literal["whatsapp", "sms"]
    sender: Literal["customer", "dealer"]
    phone: str
    ts: str
    type: Literal["text", "voice_note_transcript", "forwarded"]
    text: str


class ThreadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    thread_id: str
    dealership: str
    now: str
    messages: list[MessageInput] = Field(..., min_length=1)


class VehicleOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: Optional[str] = None
    reg_number: Optional[str] = None


class RequestedSlotOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    window: Literal["morning", "afternoon", "evening"]


class BookingOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: BookingStatusType
    slot_id: Optional[str] = None
    ticket_id: Optional[str] = None


class EscalationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    escalate: bool
    reason: EscalationReasonType


class SalesLeadOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_lead: bool
    interest: SalesInterestType
    evidence: list[str] = Field(default_factory=list)


class UsageOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    llm_calls: int = Field(..., ge=0)
    prompt_tokens: int = Field(..., ge=0)
    completion_tokens: int = Field(..., ge=0)


class TicketOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    thread_id: str
    customer_id: Optional[str] = None
    intent: IntentType
    vehicle: VehicleOutput
    issue_category: IssueCategoryType
    urgency: UrgencyType
    mood: MoodType
    requested_slot: Optional[RequestedSlotOutput] = None
    booking: BookingOutput
    escalation: EscalationOutput
    sales_lead: SalesLeadOutput
    injection_detected: bool
    needs_human: bool
    usage: UsageOutput


# --- Internal Domain Models (never leaked into official TicketOutput) ---

class ActionOutcome(str, Enum):
    CONFIRMED = "confirmed"
    DEFINITIVELY_REJECTED = "definitively_rejected"
    TEMPORARILY_UNAVAILABLE = "temporarily_unavailable"
    COMMIT_OUTCOME_UNKNOWN = "commit_outcome_unknown"


class IdentityState(str, Enum):
    VERIFIED = "verified"
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    CONFLICTING = "conflicting"
    UNKNOWN_CUSTOMER = "unknown_customer"
    LOOKUP_UNAVAILABLE = "lookup_unavailable"


class EvidenceItem(BaseModel):
    msg_id: Optional[str] = None
    speaker: Literal["customer", "dealer", "tool", "rule"]
    char_start: Optional[int] = None
    char_end: Optional[int] = None
    exact_quote: Optional[str] = None
    referenced_field: str
    stance: Literal["supporting", "contradicting"] = "supporting"
    superseded: bool = False
    rule_id: Optional[str] = None
    tool_ref: Optional[str] = None


class FlightEvent(BaseModel):
    trace_id: str
    thread_id: str
    event_type: str
    elapsed_ms: float
    stage: str
    outcome: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    evidence_ref: Optional[str] = None
    rule_id: Optional[str] = None


class PlateCandidate(BaseModel):
    reg_number: str
    msg_id: str
    char_start: int
    char_end: int
    source_span: str
    confidence: Literal["high", "medium", "low"]
    rule_id: str


class InjectionFinding(BaseModel):
    msg_id: str
    char_start: int
    char_end: int
    matched_span: str
    reason: str
    rule_id: str


class InjectionScanResult(BaseModel):
    suspicious: bool
    findings: list[InjectionFinding] = Field(default_factory=list)


class TemporalCandidate(BaseModel):
    resolved_date: Optional[date] = None
    window: Optional[Literal["morning", "afternoon", "evening"]] = None
    is_ambiguous: bool = False
    is_past_date: bool = False
    is_invalid_date: bool = False
    is_deadline_only: bool = False
    reason: Optional[str] = None
    raw_expression: str = ""
    rule_id: str = ""


class CustomerVehicleRecord(BaseModel):
    reg_number: str
    model: str
    year: Optional[int] = None
    last_service_date: Optional[str] = None
    odometer_km: Optional[int] = None
    insurance_expiry: Optional[str] = None
    open_job: Optional[dict[str, Any]] = None


class CustomerRecord(BaseModel):
    customer_id: str
    name: str
    phones: list[str]
    vehicles: list[CustomerVehicleRecord]
    pending_payment_inr: Optional[int] = None


class IdentityReconciliation(BaseModel):
    state: IdentityState
    customer: Optional[CustomerRecord] = None
    selected_vehicle: Optional[VehicleOutput] = None
    candidate_customers: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    lookup_had_transient_failure: bool = False


class SlotAvailabilityRecord(BaseModel):
    slot_id: str
    date: str
    window: Literal["morning", "afternoon", "evening"]
    available: bool
    remaining: int


class TicketCreationAck(BaseModel):
    ticket_id: str
    slot_id: Optional[str] = None
    status: str
    idempotent_replay: bool = False


class SlotRevision(BaseModel):
    msg_id: str
    action: Literal["proposed", "rejected", "changed", "confirmed", "cancelled"]
    raw_expression: str
    speaker: Literal["customer", "dealer"] = "customer"


class SemanticProposal(BaseModel):
    """Structured semantic proposal produced by LLM (M2) or stub (M1).

    This model represents *semantic interpretation only* — never executable tool commands.
    """

    intent: IntentType = "other"
    vehicle_model_mention: Optional[str] = None
    vehicle_reg_mention: Optional[str] = None
    superseded_vehicles: list[str] = Field(default_factory=list)
    customer_name_hint: Optional[str] = None
    issue_category: IssueCategoryType = "none"
    issue_symptoms: Optional[str] = None
    mood: MoodType = "neutral"
    urgency_cue: Optional[UrgencyType] = None
    car_stuck_or_urgent_today: bool = False
    slot_raw_expression: Optional[str] = None
    slot_date_iso: Optional[str] = None
    slot_window: Optional[Literal["morning", "afternoon", "evening"]] = None
    slot_is_deadline_only: bool = False
    slot_is_ambiguous: bool = False
    slot_revisions: list[SlotRevision] = Field(default_factory=list)
    escalation_legal_threat: bool = False
    escalation_safety_risk: bool = False
    escalation_angry: bool = False
    escalation_quote: Optional[str] = None
    escalation_msg_id: Optional[str] = None
    sales_is_lead: bool = False
    sales_interest: SalesInterestType = "none"
    sales_quote: Optional[str] = None
    sales_msg_id: Optional[str] = None
    sales_negated_or_decoy: bool = False
    injection_detected: bool = False
    has_legitimate_request: bool = True
    needs_human: bool = False
    ambiguity_reason: Optional[str] = None
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: Optional[int] = None
    usage_available: bool = True
    inference_error: Optional[str] = None
    is_stub: bool = False


class ProcessArtifacts(BaseModel):
    """Internal result bundle separating official TicketOutput from Flight Recorder trace."""

    ticket: TicketOutput
    raw_proposal: Optional[SemanticProposal] = None
    events: list[FlightEvent]
    evidence: list[EvidenceItem]
    identity_state: IdentityState
    commit_outcome: ActionOutcome
    customer_name: Optional[str] = None
    safe_mode_reason: Optional[str] = None
    pending_reservation_change: bool = False
    confirmed_reservation: Optional[RequestedSlotOutput] = None
    receipt_persisted: bool = False
    receipt_error_category: Optional[str] = None

export type QueueKey =
  | "immediate_attention"
  | "waiting_customer"
  | "needs_review"
  | "confirmed"
  | "sales_opportunities"
  | "all";

export type HandoverStatus = "none" | "assigned_manager" | "acknowledged";
export type SalesFollowUpStatus =
  | "new"
  | "handed_to_sales"
  | "follow_up_scheduled"
  | "closed_won"
  | "not_applicable";

export interface MessageInput {
  id: string;
  channel: "whatsapp" | "sms";
  sender: "customer" | "dealer";
  phone: string;
  ts: string;
  type: "text" | "voice_note_transcript" | "forwarded";
  text: string;
}

export interface EvidenceItem {
  msg_id?: string | null;
  speaker: "customer" | "dealer" | "tool" | "rule";
  char_start?: number | null;
  char_end?: number | null;
  exact_quote?: string | null;
  referenced_field: string;
  stance: "supporting" | "contradicting";
  superseded: boolean;
  rule_id?: string | null;
  tool_ref?: string | null;
}

export interface FlightEvent {
  trace_id: string;
  thread_id: string;
  event_type: string;
  elapsed_ms: number;
  stage: string;
  outcome: string;
  metadata: Record<string, unknown>;
  evidence_ref?: string | null;
  rule_id?: string | null;
}

export interface TicketOutput {
  thread_id: string;
  customer_id?: string | null;
  intent: string;
  vehicle: {
    model?: string | null;
    reg_number?: string | null;
  };
  issue_category: string;
  urgency: "low" | "medium" | "high";
  mood: "positive" | "neutral" | "frustrated" | "angry";
  requested_slot?: {
    date: string;
    window: "morning" | "afternoon" | "evening";
  } | null;
  booking: {
    status: "booked" | "awaiting_customer" | "not_needed";
    slot_id?: string | null;
    ticket_id?: string | null;
  };
  escalation: {
    escalate: boolean;
    reason: "angry" | "legal_threat" | "safety_risk" | "none";
  };
  sales_lead: {
    is_lead: boolean;
    interest: "new_car" | "exchange" | "accessories" | "extended_warranty" | "none";
    evidence: string[];
  };
  injection_detected: boolean;
  needs_human: boolean;
  usage: {
    llm_calls: number;
    prompt_tokens: number;
    completion_tokens: number;
  };
}

export interface CockpitThreadSnapshot {
  contract_version: string;
  thread_id: string;
  dealership: string;
  messages: MessageInput[];
  official_ticket: TicketOutput;
  customer: {
    customer_id?: string | null;
    display_name?: string | null;
    identity_state: string;
    vehicle_model?: string | null;
    vehicle_reg_number?: string | null;
  };
  supporting_evidence: EvidenceItem[];
  contradicting_evidence: EvidenceItem[];
  recommended_action:
    | "escalate_immediately"
    | "resolve_safe_mode_review"
    | "resolve_identity_or_slot_ambiguity"
    | "suggest_alternate_slot"
    | "confirm_booking_and_prep_bay"
    | "follow_up_sales_opportunity"
    | "complete_service_inquiry";
  recommended_action_summary: string;
  booking_outcome: {
    status: "booked" | "awaiting_customer" | "not_needed";
    slot_id?: string | null;
    ticket_id?: string | null;
    requested_date?: string | null;
    requested_window?: string | null;
    commit_outcome: string;
    confirmed_date?: string | null;
    confirmed_window?: string | null;
    pending_change?: boolean;
    requires_revalidation?: boolean;
    authority_notice?: string;
  };
  sales_opportunity: {
    is_lead: boolean;
    interest: string;
    evidence_quotes: string[];
  };
  human_review_reasons: string[];
  observed_slot_mentions: Array<{
    msg_id: string;
    speaker: "customer" | "dealer";
    expression: string;
    resolved_date: string;
    window?: string | null;
    role: string;
  }>;
  flight_recorder_events: FlightEvent[];
  usage_telemetry: {
    llm_calls: number;
    prompt_tokens: number;
    completion_tokens: number;
    reasoning_tokens?: number | null;
    usage_available: boolean;
    tool_calls_recorded: number;
  };
  safe_mode: {
    active: boolean;
    reason?: string | null;
    degraded_escalation_applied: boolean;
  };
}

export interface InternalAdvisorNote {
  id: string;
  author: string;
  text: string;
  created_at: string;
}

export interface WorkflowAuditEvent {
  id: number;
  thread_id: string;
  event_kind: string;
  actor: string;
  summary: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface CockpitWorkflowState {
  handover_status: HandoverStatus;
  assigned_to?: string | null;
  handover_note?: string | null;
  handover_updated_at?: string | null;
  sales_status: SalesFollowUpStatus;
  sales_note?: string | null;
  sales_updated_at?: string | null;
  internal_notes: InternalAdvisorNote[];
}

export interface CockpitInboxItem {
  thread_id: string;
  customer_display: string;
  customer_id?: string | null;
  vehicle_display?: string | null;
  vehicle_reg?: string | null;
  action_summary: string;
  intent: string;
  booking_status: string;
  urgency: string;
  escalated: boolean;
  escalation_reason: string;
  safe_mode_active: boolean;
  needs_human: boolean;
  injection_detected: boolean;
  sales_is_lead: boolean;
  sales_interest: string;
  handover_status: HandoverStatus;
  sales_status: SalesFollowUpStatus;
  channel: string;
  has_voice_note: boolean;
  latest_ts: string;
  source_kind: string;
  sample_label?: string | null;
  queues: QueueKey[];
  priority_rank: number;
}

export interface CockpitInboxResponse {
  counts: Record<QueueKey, number>;
  items: CockpitInboxItem[];
}

export interface CockpitThreadRecord {
  source_kind: string;
  sample_label?: string | null;
  model_id?: string | null;
  prompt_version?: string | null;
  latency_ms?: number | null;
  snapshot: CockpitThreadSnapshot;
  workflow: CockpitWorkflowState;
  workflow_events: WorkflowAuditEvent[];
}

export interface CockpitMeta {
  dealership: string;
  calendar_window_start: string;
  calendar_window_end: string;
  model_configured: boolean;
  provider: string;
  model: string;
  quota_breaker_open: boolean;
  quota_breaker_reason?: string | null;
  demo_mode_notice: string;
}

export interface AvailabilitySlot {
  slot_id: string;
  date: string;
  window: string;
  available: boolean;
  remaining: number;
}

export interface AvailabilityResponse {
  anchor_date: string;
  available_at_lookup_only: boolean;
  reserved: boolean;
  tool_unavailable: boolean;
  reason?: string | null;
  slots: AvailabilitySlot[];
  closed_or_missing_dates: string[];
}

export interface SimulatorPayload {
  thread_id?: string;
  scenario_id?: string;
  dealership?: string;
  now?: string;
  messages: Array<{
    sender: "customer" | "dealer";
    channel: "whatsapp" | "sms";
    type: "text" | "voice_note_transcript" | "forwarded";
    phone: string;
    text: string;
  }>;
}

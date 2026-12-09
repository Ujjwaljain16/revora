# Revora — Minimal Cockpit Integration Contract (M3)

Implemented in [agent/cockpit.py](file:///d:/Projects/Hack/Revora/agent/cockpit.py) via `build_cockpit_snapshot(thread, artifacts) -> CockpitThreadSnapshot` **without modifying `TicketOutput`** or adding persistence layers in M3.

---

## 1. Exposed Interface (`CockpitThreadSnapshot`, `contract_version = "1.0"`)

| Field | Source | Purpose in Advisor Cockpit |
|---|---|---|
| `messages` | Original `ThreadInput.messages` | Full chronological multilingual conversation timeline (`id`, `channel`, `sender`, `type`, `text`) |
| `official_ticket` | Validated `TicketOutput` | Exact grader-compliant ticket payload |
| `customer` | `IdentityReconciliation` + `TicketOutput.vehicle` | `customer_id`, `display_name`, `identity_state`, `vehicle_model`, `vehicle_reg_number` |
| `supporting_evidence` / `contradicting_evidence` | `ProcessArtifacts.evidence` (`EvidenceItem[]`) | Exact message IDs, speaker attribution, character offsets, verbatim quotes, and `rule_id`s |
| `recommended_action` / `recommended_action_summary` | Deterministic policy projection | Action-first inbox routing (`escalate_immediately`, `resolve_safe_mode_review`, `resolve_identity_or_slot_ambiguity`, `suggest_alternate_slot`, `confirm_booking_and_prep_bay`, `follow_up_sales_opportunity`, `complete_service_inquiry`) |
| `booking_outcome` | Authoritative `create_ticket` ack + `requested_slot` | Booking status, confirmed `slot_id`, `ticket_id`, requested date/window, and `ActionOutcome` |
| `sales_opportunity` | Verified `TicketOutput.sales_lead` | `is_lead`, `interest`, and verbatim customer-authored quotes |
| `human_review_reasons` | Structural signals from `ActionGuard` & `SlotGuard` | Explicit checklist of why `needs_human` or `safe_mode` fired (no opaque confidence floats) |
| `observed_slot_mentions` | Deterministic `recover_booking_slot_candidates` | Real extracted date/window spans (`customer_request`, `dealer_proposal`, `customer_accepted`, `rejected`, `deadline`) |
| `flight_recorder_events` | `ProcessArtifacts.events` | Monotonic trace events (`elapsed_ms`, `stage`, `outcome`, `rule_id`, sanitized metadata) |
| `usage_telemetry` | `TicketOutput.usage` + `SemanticProposal` + Flight Recorder | `llm_calls`, `prompt_tokens`, `completion_tokens`, `reasoning_tokens`, `usage_available`, `tool_calls_recorded` |
| `safe_mode` | `safe_mode_reason` + degraded scanner events | `active`, `reason`, `degraded_escalation_applied` |

---

## 2. Fidelity Guardrail (What We Intentionally Do NOT Expose)
- Because nested ThreadSense (`slot_revisions[]`, `superseded_vehicles[]`) reduced F1, hurt evidence grounding (`0.833`), and inflated completion tokens by `+56%` in M2.1 experiments, the cockpit contract does **not** fabricate an LLM-generated conversation revision tree. It exposes only `observed_slot_mentions` reliably parsed from message turns plus real `EvidenceItem` and `FlightEvent` receipts.

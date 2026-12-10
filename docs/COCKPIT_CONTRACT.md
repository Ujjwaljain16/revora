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

---

## 3. Backend REST Integration Endpoints ([agent/cockpit_routes.py](file:///d:/Projects/Hack/Revora/agent/cockpit_routes.py))

- `GET /api/cockpit/meta` — Dealership name, simulated calendar bounds (`2027-01-12`–`2027-01-25`), model readiness, and Safe Mode circuit-breaker flag (zero secrets or credential fingerprints).
- `GET /api/cockpit/inbox?queue=...&q=...` — Action-sorted queue counts and rows derived strictly from SQLite records.
- `GET /api/cockpit/threads/{thread_id}` — Full `CockpitThreadRecord` (`snapshot`, `workflow`, `workflow_events`, `source_kind`, telemetry).
- `POST /api/cockpit/threads/{thread_id}/handover` — Persists local manager escalation/review handover (`assigned_manager` / `acknowledged`) + audit event.
- `POST /api/cockpit/threads/{thread_id}/sales` — Persists independent Opportunity Radar follow-up status (`handed_to_sales` / `follow_up_scheduled` / `closed_won`).
- `POST /api/cockpit/threads/{thread_id}/notes` — Appends internal advisor note.
- `GET /api/cockpit/availability?anchor_date=YYYY-MM-DD` — Bounded read-only nearby open bay lookup via `MockToolsClient.slot_availability` (`available_at_lookup_only=true`, `reserved=false`).
- `POST /api/cockpit/simulate` — Executes guarded live conversation (`<= 10` msgs, `<= 2,000` chars) against the real `ActionGuardPipeline` and persists resulting snapshot (`source_kind="live_simulator"`).
- `POST /api/cockpit/reset-demo` — Resets local SQLite demo state back to curated seeded `dev_tune` examples without touching mock-tools `/admin/*`.
# Phase 4.1 reservation and advisor additions

The official `TicketOutput` schema is unchanged. `booking_outcome` additionally exposes:

- `confirmed_date`, `confirmed_window`: metadata from an actual acknowledged tool slot, never copied from an unfulfilled request; null when unverifiable.
- `pending_change`: an idempotent acknowledgement did not execute the current request (including an unexecuted cancellation or an immutable prior no-slot ticket).
- `requires_revalidation`: true for stored slot snapshots, which cannot establish that volatile mock reservations still exist.
- `authority_notice`: explains the acknowledgement-at-processing and revalidation boundary.

On a changed replay, retain the old acknowledged slot/ticket and the new requested slot. The official response uses `awaiting_customer` with `needs_human=true` for the unresolved request. Display the recorded reservation separately from the requested change. A confirmation uses only actual confirmed metadata and is suppressed for historical/unverified records.

Advisor authentication is server-side: `POST /api/cockpit/advisor/login` sets an eight-hour signed HttpOnly cookie; logout clears it. A separate `X-Revora-Advisor-Token` is supported for integrations. Authenticated reads/mutations use the live-processing workspace; ordinary visitors see shared samples plus their own overlay. Visitor cookies cannot select protected live scope. Public demo reset cannot reset the advisor workspace.

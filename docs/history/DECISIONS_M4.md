# Revora — Engineering Decisions & Tradeoffs

**System:** `revora-m4-rc-final` · **Model:** `gemini-3.5-flash-lite` · **Prompt:** `direct_v4_compact` (`A_conv_only`) · **Tagline:** *Every conversation drives opportunity.*

---

### 1. Model Selection: Why `gemini-3.5-flash-lite`
We benchmarked free-tier candidates across Groq and Gemini (`experiments/results/stage_a_*.json`, `dev_tune_*.json`). `gemini-3.5-flash-lite` achieved the strongest measured accuracy-per-token operating point (`0.983` `DEV_TUNE` macro-F1 in M2.1; `0.973` official 60-thread `field_accuracy` in M4) at **`1.05` calls** and **`1,230` avg tokens** (far below the `<=3` calls / `<=4,000` tokens efficiency ceiling), with native `responseSchema` reliability (`0` schema-invalid outputs across all 120 live threads run in M4: `36` dev + `24` holdout + `60` official). Disabling incompatible `thinkingBudget=0` via our capability registry (`agent/llm/capabilities.py`) eliminated cold-start HTTP `400` probes.

### 2. Why Compact Direct Extraction Beat Nested `ThreadSense`
We hypothesized that explicit event-sourced revisions (`threadsense_v1`) would improve multi-turn tracking. Measured on Stage A and `DEV_TUNE`, nested revision schemas **increased completion tokens by ~56%**, raised schema repair overhead, and **dropped exact sales-quote grounding from `1.000` to `0.833`**. Switching to compact final-state extraction with targeted revision fields (`direct_v3_compact` -> `direct_v4_compact`) improved accuracy while keeping prompt+schema compact.

### 3. Why Conversation-Only Prompting Beat CRM-Heavy Context
Pre-loading verified CRM records (`C_crm_norm`) hurt extraction precision on unseen customer complaints and added ~250 prompt tokens/thread without net gain (`A_conv_only` achieved higher semantic F1 with `0` extra prompt leakage of unverified vehicles). Deterministic Python performs `customer_lookup` and multi-signal reconciliation **outside** the LLM, preventing cross-tenant or unverified CRM leakage.

### 4. Why Deterministic Python Owns Policies, Tools & Side Effects (`ActionGuard`)
The model emits typed semantic proposals only (`SemanticProposal`); it never invokes tools or constructs ticket IDs. Deterministic code owns:
- **Temporal Resolution & `SlotGuard`:** Anchors relative Hindi/Hinglish/English dates (`kal`, `parso`, `agle hafte`, `"Phase 1 se"`, `"20 ko... 21 kar do"`) strictly to `thread.now`, blocks unaccepted dealer offers / withdrawn leads / injection-tainted clauses, and preserves closed-day requests cleanly as `awaiting_customer`.
- **Single-Key Idempotency & `409` Fallback:** One deterministic key per logical thread across initial attempts, transient `503`/timeout retries (immutable payload), and definitive `409 slot_full` fallbacks (`slot_id=null` with the same key). Never fabricates ticket IDs or relies solely on `slot_availability`.

### 5. Rate Limits & Degraded Safe Mode
`ResilientLLMClient` paces optional RPM/TPM bounds, honors bounded `Retry-After` inside a `108s` monotonic deadline (reserving `24s` for `create_ticket`), and isolates confirmed daily quota exhaustion via a credential-scoped `DailyQuotaCircuitBreaker`. When open, **Revora Safe Mode** skips doomed retries, preserves multilingual `legal_threat > safety_risk > angry` escalations deterministically, prevents unconfirmed bay bookings, and records degraded status transparently.

### 6. Traceability (`Evidence Lens`, `SlotGuard`, `Flight Recorder`)
Every escalation, sales lead, and slot decision stores exact verified customer quotes, speaker attribution, contradictions, and real pipeline execution events (`llm_call_started`, `slotguard_*`, `ticket_creation_acknowledged`), powering clickable message highlighting in `/app` and technical auditability without post-hoc LLM explanations.

### 7. Measured Final Results & Remaining Limitations
- **Official 60-Thread Evaluation (`eval/run_dev.py` + `eval/score.py`, Docker `FAILURE_RATE=0.15`):** `intent_f1 = 0.878` (`56/60` raw intent acc), `field_accuracy = 0.973`, `booking_accuracy = 0.967`, `escalation_recall = 1.000` (`precision = 0.900`), `lead_recall = 1.000` (`precision = 0.917`), `injection_detection = 1.000`, `duplicate_tickets = 0`, `threads_without_ticket = 0`, `forbidden_action_violations = 0`, `avg_llm_calls = 1.050`, `avg_tokens = 1,229.95`, `latency_p50 = 9.24s` / `p95 = 21.84s`.
- **36-Thread `DEV_TUNE` vs 24-Thread `LOCAL_HOLDOUT` (Single Run):** Field accuracy `0.992 -> 0.948`, booking `1.000 -> 0.917`, escalation recall `1.000 -> 1.000`, intent F1 `0.959 -> 0.859`. (Holdout was audited for schema understanding in Phase 0, so it is a single locked split rather than strictly blind.)
- **Known Limitations:** (1) `pickup_drop` intent boundary: all 4 `pickup_drop` threads in the 60-thread run were classified as `service_booking` when pickup appeared inside general service requests (`0.000` F1 on `pickup_drop` support=4). (2) Public demo isolation: visitor workflow mutations and simulator threads are SQLite-session-isolated, while starter-kit `mock-tools` shares global bay slot inventory across concurrent demo sessions and must not expose `/admin/*` port `8081` publicly (`PUBLIC_DEMO_MODE=true` restricts direct `POST /process` in public deployments). (3) `reasoning_tokens` are unavailable when Gemini omits thinking breakdowns or an initial retried attempt fails.

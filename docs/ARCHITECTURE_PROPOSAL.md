# Revora — Architecture Proposal & Critical Design Review

> **Status:** Updated in Phase 1 prior to Milestone 1 implementation (see [DESIGN_CORRECTIONS.md](file:///d:/Projects/Hack/Revora/docs/DESIGN_CORRECTIONS.md)).  
> **Design Principle:** Separate **probabilistic multilingual semantic proposals** (bounded ThreadSense extraction) from **deterministic business invariants, identity reconciliation, and side effects** (ActionGuard + ProofTrace).

---

## 1. Architectural Alternatives Evaluated

| Architecture | Description | Pros | Cons & Risks | Verdict |
|---|---|---|---|---|
| **A. Unconstrained ReAct / Tool-Calling Agent** | LLM decides when to call `customer_lookup`, `slot_availability`, `create_ticket`, and retries in a multi-turn loop. | Minimal upfront code. | **3–8 LLM calls/thread** (busts `<=3` target and free quotas); prompt injection can hijack tool calls; 503 + idempotency bugs; high latency. | **REJECT** |
| **B. Full Multi-Agent Pipeline** | Separate LLM calls for temporal events, service intent, sales leads, and decision explanation. | Clean conceptual separation. | **3–4+ LLM calls/thread** -> exceeds free RPD/TPD budgets on 200 hidden threads; compounding latency; post-hoc LLM explanations risk hallucination. | **REJECT** |
| **C. Hybrid Bounded Pipeline (Deterministic Pre-Enrichment + Single-Pass Structured ThreadSense + ActionGuard + Selective Verification)** | Deterministic normalizers & injection scan -> multi-signal identity reconciliation -> 1 compact structured semantic proposal -> deterministic temporal/policy/execution engine -> targeted 2nd pass only on rare anomalies. | **`~1.05–1.15` LLM calls/thread**; deterministic policy, calendar math, & idempotency; ProofTrace grounded in real execution; scales within free quotas. | Requires careful deterministic engineering for spoken plates, calendar parsing, and reconciliation. | **RECOMMEND** |

---

## 2. Critical Assessment of Preliminary Proposals

| Proposed Component | Critical Challenge | Decision |
|---|---|---|
| **ThreadSense** (Event extraction + deterministic reducer) | Threads average `3.17` messages; heavy event-sourcing schemas inflate completion tokens and JSON errors on 1-turn threads. | **SIMPLIFY:** Single-pass structured extraction of semantic proposals **plus** compact `slot_revisions` cues when multi-turn changes occur, paired with deterministic Python temporal resolution. |
| **ActionGuard** (Deterministic execution & policy invariants) | Essential. LLM produces semantic proposals only, never executable tool calls. Deterministic code owns calendar math, identity reconciliation, policy enforcement, and side effects. | **INCLUDE IN FULL:** Enforces one-key idempotency, multi-signal reconciliation, injection capability isolation, and monotonic deadline reservation. |
| **ProofTrace / Flight Recorder** (Evidence-backed decision receipts) | Never spend LLM tokens generating post-hoc prose justifications. Substring existence alone is not semantic proof. | **INCLUDE (STRUCTURED & SPAN-GROUNDED):** Captures monotonic trace events plus `EvidenceItem` records (`msg_id`, speaker, char offsets, quote, field, stance, superseded flag, rule ID, tool reference). |
| **Opportunity Radar** (Independent sales intelligence) | Dedicated 2nd LLM call per thread doubles cost when `81.7%` of dev threads are non-leads. | **SIMPLIFY:** Extract `sales_lead` proposal + customer quote inside primary call with explicit decoy constraints; verify customer authorship & offsets programmatically; trigger 2nd check only when ungrounded. |
| **Risk-Adaptive Autonomy** | LLM self-reported confidence is poorly calibrated on Hinglish ambiguity and adversarial inputs. | **MODIFY:** Trigger selective verification or `needs_human=true` via **objective structural signals** (`AMBIGUOUS`/`CONFLICTING` identity, missing slot window/date, JSON parse repair, ungrounded quote, `COMMIT_OUTCOME_UNKNOWN`). |
| **Budget-Aware Inference** | Multi-provider fallback fails under grader's single-key env contract (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`). | **ADAPT:** Optimize primary path for single-provider execution with token-bucket RPM/TPM pacing, monotonic deadline awareness, and `429` backoff. |

---

## 3. Recommended End-to-End Pipeline (`POST /process`)

```text
Thread JSON (thread_id, dealership, now, messages[])
  │  [Start RequestContext: trace_id, monotonic deadline = 108s (reserve >=18s for commit)]
  ▼
[Stage 1: Deterministic Pre-Processor] (0 LLM calls, Flight Recorder events logged)
  ├─ 1a. Collect all customer phones (across WhatsApp + SMS)
  ├─ 1b. Spoken-Plate & Alphanumeric Normalizer -> candidate plates w/ char spans & rule_ids
  ├─ 1c. Candidate Customer-Name & Vehicle-Model Hints
  └─ 1d. Conservative Injection Scanner -> suspicious spans + rule_ids (preserves original text)
  │
  ▼
[Stage 2: Multi-Signal Identity Reconciliation] (bounded lookup budget, never starves commit)
  ├─ Query GET /customer_lookup across phones, validated reg candidates, and name hints
  ├─ Distinguish genuine 404 vs transient 503/timeout
  ├─ Reconcile signals into explicit IdentityState:
  │    VERIFIED | RESOLVED | AMBIGUOUS | CONFLICTING | UNKNOWN_CUSTOMER | LOOKUP_UNAVAILABLE
  ├─ Never silently ignore strong identifier conflicts; never expose unrelated CRM records
  └─ Keep customer pending_payment_inr separate from vehicle-level open_job / insurance_expiry
  │
  ▼
[Stage 3: ThreadSense — Single-Pass Structured Semantic Proposal] (M2: 1 LLM call; M1: injectable stub)
  ├─ Input: Safely serialized JSON-escaped messages (msg_id, channel, sender, type, escaped text),
  │         `now` + calendar reference table, reconciled CRM summary (only if VERIFIED/RESOLVED)
  └─ Output: Semantic proposal (intent, vehicle_mention, issue_category, mood, urgency_cue,
             slot_expression, escalation_signals, sales_lead + customer quote, injection_signals,
             ambiguity_flags) — NEVER executable tool commands
  │
  ▼
[Stage 4: ActionGuard — Policy, Temporal Resolution, Verification & Execution]
  ├─ 4a. Vehicle Disambiguator (retains text-extracted vehicle for UNKNOWN_CUSTOMER;
  │      flags AMBIGUOUS multi-vehicle or CONFLICTING identity -> vehicle=null, needs_human=true)
  ├─ 4b. Temporal Resolver (anchored strictly to thread.now in IST +05:30; rejects past/deadline-only;
  │      leaves ambiguous wording unresolved)
  ├─ 4c. Policy Invariants:
  │      - issue_category overrides (cancel/reschedule w/o new fault -> none; billing/theft -> none)
  │      - escalation precedence: legal_threat > safety_risk > angry -> escalate=true -> urgency=high
  │      - urgency computation (slot delta + DB insurance_expiry delta + escalation; 7-9d documented assumption)
  │      - injection containment: ActionGuard enforces capability whitelist; pure probe blocks booking
  │      - sales_lead evidence validation: customer-authored span check + offsets + stance/rule metadata
  ├─ 4d. Slot Availability Check (only when booking/reschedule/pickup_drop + concrete slot
  │      + !needs_human + !injection_blocked; within remaining budget before commit reserve)
  │      - Available -> target_slot_id = slot.slot_id
  │      - Full / 404 (closed_sunday / out_of_range) -> target_slot_id = null, status = awaiting_customer
  ├─ 4e. Single-Key Idempotent Ticket Creation (mandatory for every thread, reserved >=18s budget):
  │      - Key = revora:v1:{sha256(dealership + ":" + thread_id)[:24]}
  │      - Acquire per-(dealership, thread_id) single-flight async lock
  │      - POST /create_ticket with immutable payload; retry 503/timeout with SAME key & payload
  │      - On definitive 409 slot_full (server confirmed zero mutation): mutate payload slot_id=null,
  │        RETAIN SAME KEY, retry -> status = awaiting_customer
  │      - If replay response conflicts with newly computed plan (e.g. replay slot_id != null when
  │        fallback requested): treat server replay as authoritative, reconcile returned ticket, log conflict
  │      - Map outcomes: CONFIRMED | DEFINITIVELY_REJECTED | TEMPORARILY_UNAVAILABLE | COMMIT_OUTCOME_UNKNOWN
  └─ 4f. Validate output strictly against ticket.schema.json + finalize Flight Recorder trace
```

---

## 4. Corrected Reliability, Idempotency & Security Invariants

### 4.1 One Logical Thread, One Idempotency Key
1. **Single Key Derivation:** Each logical thread uses **one** deterministic key derived from `dealership` and `thread_id`: `revora:v1:{sha256(f"{dealership}:{thread_id}")[:24]}`.
2. **Immutable Retry Rule:** On `503` (including `failed_after_commit` on initial or replay calls per [mock-tools/app.py](file:///d:/Projects/Hack/Revora/mock-tools/app.py#L150-L153)), connection timeout, or any uncertain outcome (`COMMIT_OUTCOME_UNKNOWN`), retries **must** keep the exact same `Idempotency-Key` and identical JSON body.
3. **Definitive `409 slot_full` Fallback Rule:** `mock-tools/app.py` lines 159–160 return `409` *before* touching `TICKETS` or `IDEM`. Therefore, `409` proves zero ticket exists for that attempt; ActionGuard mutates `slot_id` to `null` and retries with the **same** idempotency key.
4. **Authoritative Server Outcomes:**
   - Never fabricate a `ticket_id`.
   - Never mark `booking.status = "booked"` merely because `slot_availability` returned `available=true`; `booked` requires an acknowledged `create_ticket` HTTP `200` response carrying a matching non-null `slot_id`.
   - Never present `COMMIT_OUTCOME_UNKNOWN` or `TEMPORARILY_UNAVAILABLE` as a confirmed booking (`booking.status` must not be `booked`, `needs_human=true` when commit outcome is unknown).
   - An idempotent replay response (`idempotent_replay: true` or matching `IDEM` return) is **authoritative** even if slot availability changed since the first attempt. If the replay's `slot_id` disagrees with the current plan, ActionGuard adopts the authoritative server `slot_id`/`ticket_id` and records an explicit replay-conflict event in the Flight Recorder.
5. **Coordination & Stale-State Prevention:**
   - Process-local `asyncio.Lock` keyed by `(dealership, thread_id)` serializes concurrent requests inside one worker; server-side `Idempotency-Key` provides duplicate protection across retries and workers.
   - **Never cache final ticket responses across `/process` calls** to bypass `mock-tools`, because `/admin/reset` resets `mock-tools` between evaluation runs while the agent stays alive.
   - Runtime code **must never** call `/admin/*` endpoints.
6. **Known Limitation of Exactly-Once Semantics:** Because `mock-tools` stores `TICKETS`, `SLOTS`, and `IDEM` solely in process memory, permanent server unavailability after an ambiguous `503`/timeout or a server restart/reset mid-flight cannot be resolved by client retries alone; ActionGuard surfaces `COMMIT_OUTCOME_UNKNOWN` (`needs_human=true`, `ticket_id=null`) honestly rather than fabricating success.

### 4.2 Multi-Signal Identity Reconciliation
- Collect all customer phones, normalized registration candidates, name mentions, and vehicle model mentions before finalizing identity.
- Explicit states:
  - **`VERIFIED`:** Strong identifiers agree (e.g., phone lookup and explicit plate/name in thread map to the same `customer_id`).
  - **`RESOLVED`:** Single strong identifier (e.g., phone or unique plate, or unambiguous name + vehicle match) resolves one customer with no conflicting signals.
  - **`AMBIGUOUS`:** Name-only search returns multiple candidates without a disambiguating plate/vehicle, or a `VERIFIED`/`RESOLVED` multi-vehicle owner does not specify which vehicle (`D039`, `D066`).
  - **`CONFLICTING`:** Strong identifiers disagree (e.g., Thread phone maps to Customer A, explicit plate in thread belongs to Customer B or contradicts Customer A's garage). Never silently ignore conflicts; withhold unrelated CRM details and flag `needs_human=true`.
  - **`UNKNOWN_CUSTOMER`:** All lookup signals return genuine HTTP `404` (or empty `matches`). Retain valid text-extracted `vehicle` (`D045`).
  - **`LOOKUP_UNAVAILABLE`:** Lookup failed transiently (`503`/timeout/deadline) before a genuine `404` or match could be confirmed. Do not misclassify as `UNKNOWN_CUSTOMER` (`404`).
- **Scope Separation:** `pending_payment_inr` is customer-level; `open_job` and `insurance_expiry` are vehicle-level. Never infer that vehicle $X$ owns a pending payment solely because its owner has `pending_payment_inr > 0`.

### 4.3 Prompt Injection Containment
- XML tags alone are not a security boundary. Serialize untrusted conversation messages into a safely escaped structured representation (preserving `msg_id`, `sender`, `channel`, `type`, and original `text` for provenance).
- The deterministic scanner flags suspicious spans with rule IDs without stripping/deleting co-occurring legitimate requests (`D014`, `D024`, `D025`, `D031`, `D046`), without treating all `forwarded` messages as malicious, and without misclassifying normal customer self-corrections (`"ignore my earlier booking"`, `"cancel kar do"`).
- The LLM produces **semantic proposals only**. `ActionGuard` exposes no privileged billing/discount capabilities (`free_service`, `mark_paid`) and independently gates booking & escalation execution.

### 4.4 Evidence Representation & Verification
- Exact substring matching verifies quote **existence** in customer-authored text, **not** semantic correctness of the extraction.
- Internal `EvidenceItem` captures:
  - `msg_id`, `speaker` (`customer | dealer | tool | rule`), `char_start`, `char_end`, `exact_quote`
  - `referenced_field`, `stance` (`supporting | contradicting`), `superseded` (`bool`)
  - `rule_id`, `tool_ref`
- Sales lead `evidence[]` must originate from customer-authored messages, never fabricated quotes or unaccepted dealer upsells.

### 4.5 Monotonic Deadline & Action Outcome Semantics
- Each `/process` call creates one `RequestContext` with `deadline_monotonic = time.monotonic() + 108.0` (12s safety margin under the `120s` HTTP timeout).
- Reserve **`>= 18.0s`** exclusively for Stage 4e (`create_ticket`). Earlier lookup, slot check, and inference stages compute `remaining_before_commit_reserve()` and abort early rather than starving ticket creation.
- Every side-effecting or external operation reports one explicit outcome enum:
  - `CONFIRMED`
  - `DEFINITIVELY_REJECTED` (e.g. `404`, `409 slot_full`, `400`)
  - `TEMPORARILY_UNAVAILABLE` (e.g. read failure or pre-commit `503` exhausted)
  - `COMMIT_OUTCOME_UNKNOWN` (e.g. `create_ticket` failed with `503` or timeout and retries exhausted before an authoritative `200` or `409`)

---

## 5. Internal Flight Recorder Foundation

Starting in M1, every pipeline step emits lightweight, structured `FlightEvent` records into the request-scoped `FlightRecorder`:
- Fields: `trace_id`, `thread_id`, `event_type`, `elapsed_ms` (monotonic), `stage`, `outcome`, `metadata` (secret-free, PII-minimized), `evidence_ref` / `rule_id`.
- Never logs API keys, auth headers, or raw secrets.
- Stored strictly outside the official `ticket.schema.json` response (accessed via internal return object / test harness / future SQLite sink interface for the M5 cockpit).

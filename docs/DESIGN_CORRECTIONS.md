# Revora — Phase 1 Design Correction Note

This note records the mandatory corrections applied to Phase 0 planning documents prior to Milestone 1 implementation.

1. **Single Idempotency Key per Logical Thread (`ARCHITECTURE_PROPOSAL.md`):**
   - Removed the second key (`-fallback`) design. One deterministic, namespaced key (`revora:v1:{sha256(dealership + ":" + thread_id)[:24]}`) is used per logical thread.
   - Retries after `503`, timeouts, or `COMMIT_OUTCOME_UNKNOWN` strictly reuse the identical key and immutable payload.
   - Only on a **definitive `409 slot_full`** (where `mock-tools/app.py` lines 159–160 confirm zero state mutation occurred) does ActionGuard mutate `slot_id` to `null` while **retaining the original idempotency key**.
   - Replayed server responses are authoritative; conflicts between a server replay and a newly computed action plan are reconciled in favor of the authoritative replay and logged.
   - Cross-request final-ticket caching across `/process` calls is prohibited so `/admin/reset` never serves stale tickets; process-local locks supplement (never replace) server-side idempotency; `/admin/*` endpoints are strictly forbidden in runtime code.

2. **Multi-Signal Identity Reconciliation (`ARCHITECTURE_PROPOSAL.md`):**
   - Replaced first-match lookup with multi-signal reconciliation across all customer phones, extracted registration candidates, name hints, and model mentions.
   - Added 6 explicit identity states (`VERIFIED`, `RESOLVED`, `AMBIGUOUS`, `CONFLICTING`, `UNKNOWN_CUSTOMER`, `LOOKUP_UNAVAILABLE`), distinguishing genuine `404` from transient `503`/timeout failures.
   - Strong identifier conflicts no longer silently pick one record; unverified/conflicting threads never expose unrelated CRM records; unregistered customers preserve text-extracted vehicles; customer-level `pending_payment_inr` is never attributed to a specific vehicle without explicit evidence.

3. **Prompt Injection Containment & Evidence Schema (`ARCHITECTURE_PROPOSAL.md`):**
   - Clarified that XML tags alone are not a security boundary; structured JSON-escaped payloads + strict ActionGuard capability separation treat LLM outputs as semantic proposals, not executable commands.
   - Scanner preserves legitimate co-occurring text, does not mark all `forwarded` messages malicious, and ignores benign self-corrections (`"ignore my earlier booking"`).
   - Upgraded internal `EvidenceItem` schema (`msg_id`, `speaker`, `char_start`, `char_end`, `exact_quote`, `referenced_field`, `stance`, `superseded`, `rule_id`, `tool_ref`), noting substring verification proves existence rather than semantic correctness.

4. **Monotonic Deadline & Action Outcome Semantics (`ARCHITECTURE_PROPOSAL.md`):**
   - Enforced a single request-scoped monotonic deadline (`108s` internal budget with `12s` margin below `120s`, reserving `>=18s` for `create_ticket`).
   - Formalized internal outcomes: `CONFIRMED`, `DEFINITIVELY_REJECTED`, `TEMPORARILY_UNAVAILABLE`, `COMMIT_OUTCOME_UNKNOWN`. Unknown commits are never reported as `booked`.

5. **Corrected Quota Math & Catalog Refresh (`MODEL_RESEARCH.md`):**
   - Removed the erroneous claim that `1,300 tokens/thread` fits a `200,000 TPD` limit for `200` threads (`200 × 1,300 = 260,000 > 200,000`).
   - Recalculated budgets including retries, verification overhead, schema prompts, and potential reasoning tokens, enforcing **>= 20% quota headroom**.
   - Updated model catalog observations (`Gemini 3.x/4` / `Gemma 3/4` vs deprecated `2.5 Flash`; Groq `gpt-oss-120b`/`20b` & `qwen/qwen3.8-27b` vs deprecated Llama 3.1/3.3), flagging all limits for live verification without choosing a model prematurely.

6. **Frozen Evaluation Rigor (`EVALUATION_PLAN.md`, `IMPLEMENTATION_PLAN.md`, `splits_manifest.json`):**
   - Froze the exact `36 / 24` split in [splits_manifest.json](file:///d:/Projects/Hack/Revora/docs/splits_manifest.json) with zero discretionary swaps and strict holdout isolation.
   - Added identical initial `mock-tools` state requirement for paired counterfactual/ablation runs, risk-coverage evaluation, and per-class support counts, framing all accuracy numbers strictly as target goals.

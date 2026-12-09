# Revora — Intelligence Architecture Design (M2.1 Finalized)

> **Guiding Finding:** Empirical ablation on `dev_tune` (`36` threads) showed that a **compact direct-extraction model (`direct_v3_compact`) paired with conversation-only input (`A_conv_only`)** outperformed both nested `threadsense_v1` extraction and CRM-stuffed prompts (`B_crm`/`C_crm_norm`) on macro-F1 (`0.983` with verification disabled in Arm B vs `0.945`/`0.911`), raw intent accuracy (`0.972` vs `0.917`), evidence validity (`1.000` vs `0.833`), and token efficiency (`1,058.9` vs `2,204.4` tokens/thread).

---

## 1. M2.1 Baseline Configuration ([agent/config.py](file:///d:/Projects/Hack/Revora/agent/config.py))

| Parameter | M2.1 Baseline Setting | Verified Reason & Caveat |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | Verified free tier via standard grader env vars |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Matched `2.5-flash` accuracy with `2.27s` vs `48.2s` Stage A p95 & `500 RPD` observed on test key |
| `prompt_strategy` | `direct_v3_compact` (`bef1a744a8cd`) | `-44.5%` prompt tokens vs `v1`, `0.983` macro-F1 (`0.972` raw acc) in Arm B (`--no-verify`) |
| `context_mode` | `A_conv_only` | `ActionGuard` already reconciles CRM/plates/jobs deterministically; CRM hints diluted attention |
| `llm_thinking_budget` | `0` (capability-skipped on unsupported models in M3) | Avoids first-call `400` retry on models rejecting `thinkingBudget=0` |
| `enable_targeted_verification` | `False` in Arm B (`0.983` baseline); conditional structural checks only in M3 | Do NOT attribute Arm B's `0.983` score to verification-enabled runs; Arm C was interrupted at `D046` |

---

## 2. What Was Simplified or Rejected Based on Evidence

1. **Rejected Heavyweight `threadsense_v1` Schema (`slot_revisions[]`, `superseded_vehicles[]`):**
   On both `gemini-3.5-flash-lite` and `gemini-2.5-flash`, forcing nested revision arrays dropped raw evidence validity from `1.000` to `0.833`, reduced mood accuracy (`0.861 -> 0.778`), hurt `2.5-flash` F1 (`0.945 -> 0.911`), and inflated completion tokens by `+56%` (`276 -> 431`). Direct final-state rules (chronological revisions + superseded vehicles evaluated in reasoning/prompt rules rather than verbose JSON arrays) outperformed cleanly.
2. **Rejected Prompt Calendar Table (`1,100` chars):**
   Replacing the 15-day lookup table with `now` + `now_weekday` and Python `resolve_temporal_expression` preserved exact slot resolution accuracy while cutting prompt chars by `~45%`.
3. **Rejected LLM `context_mode=B_crm / C_crm_norm`:**
   Because `ActionGuard` + `reconcile_identity` already resolve customers/vehicles, open jobs, insurance expiry, and spoken plates from `customer_lookup` authoritatively, passing extra CRM JSON & heuristic hints into the LLM prompt increased tokens (`+149` tokens/thread) and slightly hurt accuracy (`B_crm` F1 `0.939` vs `A_conv_only` `0.945`). Retained secondary CRM lookup inside `ActionGuard` when LLM surfaces `vehicle_reg_mention` or `customer_name_hint` on `UNKNOWN_CUSTOMER`.
4. **Removed `"identity_conflict_review"` Verification Trigger:**
   A second LLM call cannot resolve conflicting trusted CRM data; deterministic `CONFLICTING` status in `reconcile_identity` handles it directly with `needs_human=True`.
5. **Fixed Two Deterministic Pipeline Flaws Found in M2.1 E2E:**
   - [agent/deterministic/identity.py](file:///d:/Projects/Hack/Revora/agent/deterministic/identity.py#L145-L160): `_pick_vehicle_for_customer` now prioritizes LLM `vehicle_model_mention` before regex substring order (fixes multi-car selection on `D040`).
   - [agent/pipeline/action_guard.py](file:///d:/Projects/Hack/Revora/agent/pipeline/action_guard.py#L197): `needs_human` is computed from structural uncertainty (`AMBIGUOUS`/`CONFLICTING`/`LOOKUP_UNAVAILABLE`, ambiguous slot dates, `inference_error`, unconfirmed booking commits) rather than trusting raw LLM `needs_human` (which over-flagged `20/36` valid self-serve threads).

---

## 3. Provider Resilience, Quota Circuit Breaker & Degraded Safety Path

- **No Silent Stub Fallback ([agent/main.py](file:///d:/Projects/Hack/Revora/agent/main.py#L23-L33)):** `DeterministicStubExtractor` is active **only** when `LLM_PROVIDER=stub`. Missing credentials or unsupported providers fail loudly (`CONFIG_ERROR`).
- **Gemini `400 thinkingConfig` Fallback ([agent/llm/providers.py](file:///d:/Projects/Hack/Revora/agent/llm/providers.py)):** Models such as `gemini-3.5-flash-lite` reject `thinkingBudget=0` with HTTP `400` without containing the word `"thinking"` in `body`. Any non-credential `400` triggers one automatic schema-only retry, caches `_disable_thinking_cfg=True` on the provider instance, and counts the failed `400` call in `usage.calls`.
- **RPM vs RPD Classification & `DailyQuotaCircuitBreaker` ([rate_limiter.py](file:///d:/Projects/Hack/Revora/agent/llm/rate_limiter.py)):** Checks `per minute` / `rpm` / `tpm` **before** daily keywords so Gemini `"Quota exceeded ... per minute"` stays retryable (`RATE_LIMITED`), while confirmed `GenerateRequestsPerDay...` (`QUOTA_EXHAUSTED`) trips `DailyQuotaCircuitBreaker` (`3600s` cooldown). Subsequent threads fail fast in `0ms` with `llm_calls=0`.
- **Degraded Mode Safety ([action_guard.py](file:///d:/Projects/Hack/Revora/agent/pipeline/action_guard.py)):** When inference is unavailable (`429`/exhausted/timeout/`503`), Revora preserves `reconcile_identity`, `injection_scanner`, strengthened `scan_high_risk_escalation` (`legal_threat > safety_risk > angry`), sets `needs_human=True` and `target_slot_id=None` (never inventing slot bookings), and commits the required thread ticket cleanly inside the `24s` `commit_reserve_s` window.
---

## 4. M3 Refinements (Urgency, Slot Recovery, SlotGuard, Safe Mode, Capabilities)
- **Model Capabilities & Credential-Scoped Circuit Breaker ([capabilities.py](file:///d:/Projects/Hack/Revora/agent/llm/capabilities.py), [rate_limiter.py](file:///d:/Projects/Hack/Revora/agent/llm/rate_limiter.py)):** Skips `thinkingConfig` cleanly upfront on `gemini-3.5-flash-lite` (avoiding first-call HTTP `400`), retains dynamic `400` fallback for unknown models, and scopes `DailyQuotaCircuitBreaker` by `(provider, model, sha256_credential_scope)` with zero secret exposure.
- **Urgency Calibration ([temporal.py](file:///d:/Projects/Hack/Revora/agent/deterministic/temporal.py)):** Consumes `requested_date`, `unresolved_slot_date` (missing-window bookings), active `deadline_date`s (`status_query` / `insurance_renewal`), explicit `'this week'`/`'is hafte'` phrases, and true vehicle immobilization rather than raw keyword hits; preserves the documented `7–9 day -> medium` policy.
- **Conservative Slot Recovery & `SlotGuard` ([slot_guard.py](file:///d:/Projects/Hack/Revora/agent/pipeline/slot_guard.py)):** Recovers omitted booking slots only when one unambiguous active customer request exists; blocks unaccepted dealer proposals, deadline leaks, withdrawn cancellations, injection-tainted spans, and withdrawn sales leads while emitting supporting/contradicting `EvidenceItem`s.
- **Revora Safe Mode ([injection_scanner.py](file:///d:/Projects/Hack/Revora/agent/deterministic/injection_scanner.py)):** Multilingual degraded-mode escalation detector preserving `legal_threat > safety_risk > angry` precedence (`1.000` recall and `1.000` precision measured across 36-thread offline Safe Mode `dev_tune` run).
- **Cockpit Contract ([agent/cockpit.py](file:///d:/Projects/Hack/Revora/agent/cockpit.py)):** Deterministic `CockpitThreadSnapshot` projection ([COCKPIT_CONTRACT.md](file:///d:/Projects/Hack/Revora/docs/COCKPIT_CONTRACT.md)) without altering `TicketOutput`.

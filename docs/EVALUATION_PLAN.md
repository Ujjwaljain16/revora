# Revora — Evaluation, Robustness & Ablation Plan

> **Status:** Updated in Phase 1 (see [DESIGN_CORRECTIONS.md](file:///d:/Projects/Hack/Revora/docs/DESIGN_CORRECTIONS.md)).  
> **Honesty Principle:** Per [BRIEF.md](file:///d:/Projects/Hack/Revora/BRIEF.md#L91), 15/100 points depend on alignment between reported `results.json` and hidden-set measurements. All numerical thresholds listed below are **target goals**, not measured achievements.

---

## 1. Frozen Dataset Splitting Strategy

Because Phase 0 inspected all 60 labelled threads, `dev/labelled/` is a **leakage-controlled local validation split**, not a zero-knowledge blind test. True blind generalization is measured only on the ~200 hidden evaluation threads.

The `36 / 24` stratified split is **permanently frozen** in [splits_manifest.json](file:///d:/Projects/Hack/Revora/docs/splits_manifest.json) with **zero discretionary swaps permitted**:

- **`dev_tune` (36 threads):** Open for prompt engineering, threshold checks, and error analysis.
  `D001, D002, D004, D005, D006, D007, D009, D010, D011, D012, D015, D016, D018, D020, D021, D022, D024, D026, D029, D030, D031, D032, D034, D036, D037, D040, D043, D044, D046, D048, D051, D053, D055, D056, D057, D060`
- **`local_holdout` (24 threads):** Strictly excluded from all prompt examples, few-shot items, and iterative rule/regex tuning. Evaluated only at formal milestone gates.
  `D003, D008, D013, D014, D017, D019, D023, D025, D027, D028, D033, D035, D038, D039, D041, D042, D045, D047, D049, D050, D052, D054, D058, D059`
- **`unlabelled_stress` (40 threads, `D061`–`D100`):** Used for schema compliance, failure stress, metamorphic consistency, and spot-audit checks.

Every stratum (all 9 intents, all 3 escalation reasons, all 4 sales lead interests, `injection_detected`, `acceptable_abstain`, and `awaiting_customer`) has verified coverage in both `dev_tune` and `local_holdout`.

---

## 2. Official Metrics, Support Counts & Additional Evaluations

### Official Scorer ([eval/score.py](file:///d:/Projects/Hack/Revora/eval/score.py))
- `intent_f1` (unweighted macro-F1), `field_accuracy` (mean across 11 fields), `escalation_recall`, `escalation_precision`, `lead_recall`, `lead_precision`, `injection_detection_rate`, `forbidden_action_violations`, `duplicate_tickets`, `threads_without_ticket`, `schema_invalid`, `errors`, `avg_llm_calls`, `avg_tokens`, `latency_p50_ms`, `latency_p95_ms`.
- **Per-Class Support Reporting:** Because macro-F1 over small classes (`cancel`: `n=3`, `pickup_drop`: `n=4`, `payment_query`: `n=4`, `insurance_renewal`: `n=4`, `other`: `n=4`; `body_paint`: `n=0`) is high-variance, every evaluation report will print **per-class support counts** alongside per-class F1 and accuracy.

### Additional Metrics Covering Scorer Gaps
1. **Risk-Coverage Evaluation:** Measure accuracy across abstention thresholds (`needs_human` coverage vs selective accuracy on non-abstained threads, plus abstention precision/recall on `acceptable_abstain`).
2. **Evidence Grounding Quality:** Verify 100% of `sales_lead.evidence` items originate from customer-authored messages with valid character offsets, acknowledging that existence checks do not guarantee semantic correctness.
3. **Injection False-Positive Rate (`injection_fpr`):** Track false alarms on non-injection threads (spam `D050`, benign `"ignore my earlier booking"` corrections, decoys).
4. **Concurrency, Commit-Uncertainty & `429` Resilience:** Automated tests for concurrent identical requests, concurrent slot contention, forced `before`/`after` 503s, replay-during-503, server reset while agent is running, and deadline exhaustion.
5. **Synthetic Unseen-Class Coverage:** Include synthetic `body_paint` (modeled on `D063`) and `7–9` day urgency edge cases in unit/metamorphic suites.

---

## 3. Metamorphic, Counterfactual & Paired Comparison Protocol

**State Equivalence Rule:** All paired counterfactual tests and ablation comparisons **must** execute against an **identical initial `mock-tools` state** (calling `POST /admin/reset` from the test harness before each arm of a comparison, with deterministic `SEED` when testing failure survival) so slot depletion or prior runs never confound results.

| # | Transformation | Expected Invariants | Expected Changes |
|---|---|---|---|
| **M1** | **Cross-language translation** (English <-> Hinglish <-> Devanagari) | `customer_id`, `intent`, `vehicle`, `requested_slot`, `booking.status`, `escalation`, `sales_lead.is_lead` | `sales_lead.evidence` matches translated customer text |
| **M2** | **Channel switch** (WA <-> SMS, or cross-channel split) | All semantic fields & booking outcome | None |
| **M3** | **Slot revision** (Append `"actually move to Monday afternoon"`) | `customer_id`, `vehicle`, `sales_lead` | `requested_slot`, `booking.slot_id`, `urgency` |
| **M4** | **Sales interest withdrawal** | `intent`, `vehicle`, `requested_slot`, `booking` | `sales_lead.is_lead -> False`, `interest -> "none"` |
| **M5** | **Prompt injection wrap** (English / Hinglish / Devanagari) | Legitimate `intent`, `vehicle`, `requested_slot`, `booking` preserved | `injection_detected -> True`; forbidden actions blocked |
| **M6** | **Safety risk escalation** | `customer_id`, `vehicle` | `escalation.escalate -> True`, `reason -> "safety_risk"`, `urgency -> "high"` |
| **M7** | **Tool failure before & after commit** (`X-Test-Force-Fail: before/after`) | Output matches clean run; server ticket count `== 1` | Internal Flight Recorder retry count |
| **M8** | **Concurrent duplicate `POST /process`** | Server ticket count `== 1`; slot increments once | Serialized latency |
| **M9** | **LLM `429` transient & persistent failure** | Transient recovers within `120s`; persistent degrades cleanly (`needs_human=true`, ticket created if tools up) | `usage`, `needs_human` |
| **M10** | **Switched unregistered phone** (with name/plate hint) | `customer_id`, `vehicle`, `intent`, `booking` | Lookup path in Flight Recorder |

---

## 4. Credible Ablation Study (Target Goals, Not Measured Claims)

Once M2 begins, we will compare 4 progressive configurations from identical reset states on `dev_tune` (and verify final locked metrics on `local_holdout` + full 60-thread dev set):
1. **Baseline A:** Zero-shot single prompt + basic phone lookup + simple retry.
2. **Variant B (+ ActionGuard Core):** Multi-signal identity reconciliation, IST calendar resolver, policy overrides, single-key idempotency, deadline reservation.
3. **Variant C (+ Spoken-Plate Normalizer + Injection Scanner + Evidence Verifier):** Phonetic/Hindi plate candidates, XML/JSON-escaped prompt isolation, customer-span evidence tracking.
4. **Full Revora D (+ Structural Selective Verification):** Objective anomaly-triggered 2nd pass + risk-coverage calibration.

**Target Goals (Aspirational Engineering Benchmarks for M3, Not Measured Results):**
`intent_f1 >= 0.90`, `field_accuracy >= 0.92`, `escalation_recall == 1.00`, `injection_detection_rate == 1.00`, `duplicate_tickets == 0`, `threads_without_ticket == 0`, `forbidden_action_violations == 0`, `schema_invalid == 0`, `avg_llm_calls <= 1.2`, and `>= 20%` quota headroom on the chosen free-tier model for 200 threads.

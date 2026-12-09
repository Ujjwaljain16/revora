# Revora — M2.1 Error Attribution & Post-Benchmark Analysis

> **Scope:** Strictly `dev_tune` (`36` threads). `local_holdout` (`24` threads) remains sealed for M3/final evaluation.

---

## 1. Raw Semantic vs End-to-End Error Attribution (`Arm B: dev_tune_e2e_3.5-flash-lite_direct_v3_compact_A_noverify`)

Using [experiments/error_attribution.py](file:///d:/Projects/Hack/Revora/experiments/error_attribution.py) against live Docker `mock-tools` (`FAILURE_RATE=0.15`, `1–3s` delay):
- **`threads_with_errors` (critical attribution buckets): `4 / 36`** (`intent`, `booking`, `escalation`, `sales_lead`, `identity`).
- **Bucket Counts:**
  - `identity_lookup_error`: **`2`** (`D002`, `D060` — single-vehicle customer returned cleanly by `customer_lookup`, whereas supplied labels expect `vehicle: null` alongside `acceptable_abstain: true`).
  - `model_misunderstanding`: **`2`** (`D005`, `D022`).
  - `temporal_resolution_error`: **`0`**.
  - `deterministic_policy_override`: **`0`**.
  - `evidence_validation_error`: **`0`** (`100%` of sales leads matched verbatim customer quotes).
  - `tool_execution_failure`: **`0`** (all transient mock-tool `503` failures recovered cleanly without duplicates or lost commits).
  - `inference_degraded_or_schema`: **`0`** (`Arm B`).

---

## 2. Exact Per-Thread Mismatches in Winning Run (Arm B)

| Thread | Bucket / Field | Expected | Predicted (`direct_v3_compact` + `ActionGuard`) | Root Cause & M3 Action |
|---|---|---|---|---|
| **`D022`** | `intent`, `issue_category` | `service_booking`, `periodic_service` | `reschedule`, `none` (`booking=booked`) | Model read multi-turn date discussion as changing an existing slot rather than creating a fresh booking; refine `service_booking` vs `reschedule` boundary (only reschedule when an *already-confirmed* booking exists). |
| **`D005`** | `requested_slot`, `urgency` | `2027-01-17 morning`, `medium` | `None`, `low` (`awaiting_customer`) | Intermittent single-run miss on `"Sunday ko free hu, subah 10 baje"` (`Arm C` with identical config extracted `2027-01-17 morning` cleanly). Deterministic slot-cue check + retry/prompt reinforcement in M3. |
| **`D002`, `D060`** | `vehicle` (label quirk) | `null` | `Maruti Baleno` (`KA04ZU9220` / `KA53TR4260`) | `ActionGuard` correctly resolved the customer's sole vehicle and flagged `needs_human=True`; ground truth encodes `vehicle: null` under `acceptable_abstain`. Preserve safe `needs_human=True` policy; align abstain rules in M3 only if generally sound. |
| **`D009`** | `issue_category` | `other` | `periodic_service` | Minor distinction between general checkup vs `other` complaint. |
| **`D029`, `D060`** | `mood` | `frustrated` / `neutral` | `angry` / `frustrated` | Notice on `D029` `escalation` remained `False` (`escalation P/R = 1.0/1.0`); tune `angry` vs `frustrated` boundary carefully in M3. |
| **`D002, D005, D007, D026, D043, D056`** | `urgency` (`6` of `12` total field mismatches) | `medium` (`D002, D005, D007, D026, D056`), `medium` (`D043`) | `low` (5×) / `high` (1×) | **Highest-leverage M3 fix:** Inspect `_enforce_urgency` in `ActionGuard` — semantic `urgency_cue` and slot-proximity rules under-classify near-term/same-week service/insurance requests as `low`. |

---

## 3. Degraded-Mode Validation Under Live `500 RPD` Exhaustion (Arm C + Docker)

During `Arm C` (after `~470+` cumulative API calls earlier that day on the same free-tier key):
- **`D046`** triggered real Gemini HTTP `429` (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`, `limit=500`), tripping `DailyQuotaCircuitBreaker`.
- **`D048..D060`** bypassed network inference immediately (`0` calls wasted), preserved `schema_validity=1.000`, `duplicate_tickets=0`, `threads_without_ticket=0`, and deterministic `vehicle`/`customer_id` resolution, setting safe `needs_human=True`.
- **Observed Gap in Degraded Mode:** On `D051` (`angry` customer without legal/safety keywords), M2.1's offline `scan_high_risk_escalation` intentionally checked only legal and safety cues and therefore missed `"angry"` (`escalation_recall = 0.800` / `4/5` in truncated Arm C, whereas `D030` legal threat was preserved both in Arm C and inside Docker Compose). Strengthening Safe Mode for clear anger/abuse/public-complaint threats is addressed in M3.
- **Note on Arm C Completeness & Verification Attribution:** Arm C (`--verify`) hit daily `500 RPD` exhaustion at `D046` (`27` healthy + `9` degraded threads), so it is **not** a complete healthy comparative run. Meanwhile, Arm B (`--no-verify`) ran all `36` healthy threads (`46` total LLM calls: `26` single-call + `10`×`2`-call retries/fallback, `0` verification calls).

---

## 4. Recommended M3 Focus Areas (Before Unsealing `local_holdout`)

1. **Urgency Calibration:** Fix the `low` vs `medium` mismatch pattern accounting for half of all field errors in Arm B without overfitting thread IDs.
2. **`service_booking` vs `reschedule` Boundary:** Tighten prompt guidance (`reschedule` only when an existing booked slot or job is already established).
3. **Resilient Temporal Slot Rescue:** When `intent in ("service_booking", "reschedule", "pickup_drop")` and `slot_raw_expression` is null despite customer messages containing Hindi/English weekday/time cues (`D005`), run a deterministic/targeted extraction fallback.
4. **Full M3 Holdout Gate & Metamorphic Suite:** Run counterfactual/metamorphic checks and execute the locked 24-thread `local_holdout` evaluation once.

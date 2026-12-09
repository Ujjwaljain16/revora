# Revora — M3 Refinement, Safety & Release Candidate Report

> **Status (2026-12-09):** Offline unit, reliability, SlotGuard, Safe Mode, and metamorphic suites verified (`103 passed`). **Release Candidate `revora-m3-rc1` frozen** in [release_candidate_manifest.json](file:///d:/Projects/Hack/Revora/experiments/release_candidate_manifest.json).  
> **Live Quota Blocker:** Same-day Gemini test key (`500 RPD` cap; resets midnight PT = `08:00 UTC` / `13:30 IST`) ran `D001` and `D002` cleanly (`calls=1` each) before hitting `429` at `D004`. Full 36-thread healthy `dev_tune`, locked 24-thread `local_holdout`, and healthy (`200 OK`) live inference inside Docker remain blocked until daily quota reset or fresh API credentials. Per M3 rules, `local_holdout` was **not** consumed in a degraded run.

---

## 1. Experiment & Change Ledger

| Change | Hypothesis | Verification | Outcome |
|---|---|---|---|
| **Capability Registry + Credential-Scoped Breaker** ([capabilities.py](file:///d:/Projects/Hack/Revora/agent/llm/capabilities.py), [rate_limiter.py](file:///d:/Projects/Hack/Revora/agent/llm/rate_limiter.py)) | Skip known-incompatible `thinkingBudget=0` on `gemini-3.5-flash-lite` cleanly on call 1 and isolate daily quota trips per credential SHA-256 scope | Unit mocked HTTP tests + live `D001`/`D002` (`calls=1`, `usage_available=True`) | **Retained** (saved 1 HTTP `400` round-trip per cold start) |
| **Urgency Calibration** ([temporal.py](file:///d:/Projects/Hack/Revora/agent/deterministic/temporal.py), [action_guard.py](file:///d:/Projects/Hack/Revora/agent/pipeline/action_guard.py)) | Missing-window dates (`D002`), active deadline dates (`D043`, `D056`), and `'this week'`/`'is hafte'` cues (`D007`, `D026`) map deterministically to schema boundaries; `car_stuck_or_urgent_today` requires actual immobilization or `<=1d` anchor | Parameterized boundary tests (`0–16d`) + live `D002` (`medium`) + offline `D007` Safe Mode (`medium`) | **Retained** |
| **`service_booking` vs `reschedule`** ([prompts.py](file:///d:/Projects/Hack/Revora/agent/llm/prompts.py), `direct_v4_compact:c1e4cae169db`) | Clarify that slot changes during initial negotiation stay `service_booking`, while `reschedule` requires an already-established booking | Metamorphic multi-turn negotiation + full 36-thread `dev_tune` pending quota reset | **Retained (provisional until full live `dev_tune`)** |
| **Conservative Slot Recovery** ([temporal.py](file:///d:/Projects/Hack/Revora/agent/deterministic/temporal.py)) | Recover omitted slots only when 1 unique, non-rejected, non-historical, non-deadline active customer request exists; flag multi-candidate ambiguity for verification | Synthetic `SYN_REC_1` (Sunday `2027-01-17 morning` -> `awaiting_customer`) & `SYN_AMB_1` | **Retained** |
| **`SlotGuard` Counter-Evidence** ([slot_guard.py](file:///d:/Projects/Hack/Revora/agent/pipeline/slot_guard.py)) | Block unaccepted dealer proposals, withdrawn cancellations, deadline-only leaks, injection-tainted slots, and withdrawn sales leads | Synthetic `SYN_SG_1`/`SYN_SG_2` + metamorphic withdrawal suite | **Retained** |
| **Strengthened Revora Safe Mode** ([injection_scanner.py](file:///d:/Projects/Hack/Revora/agent/deterministic/injection_scanner.py)) | Add Hinglish/Devanagari anger & public-review threat cues while preserving `legal_threat > safety_risk > angry` and zero false positives on polite complaints/routine brake maintenance | Full 36-thread `dev_tune` simulated quota exhaustion ([dev_tune_safemode_eval.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_safemode_eval.json)) | **Retained (`1.000` esc recall/prec, `1` HTTP call)** |

---

## 2. Baseline (M2.1 Arm B) vs M3 Measured Results

| Metric | M2.1 Arm B Baseline (`direct_v3_compact`, `--no-verify`, healthy) | M3 Safe Mode Full 36-Thread (`simulated_429`, offline) | M3 RC Partial Live (`dev_tune_e2e_m3_rc_verify.json`, 2 healthy + 34 Safe Mode) |
|---|---|---|---|
| `intent_f1` / `raw_acc` | `0.983` / `0.972` | Safe fallback (`needs_human=True` 36/36) | Interrupted at `D004` (`429`) |
| `escalation_recall / precision` | `1.000 / 1.000` | **`1.000 / 1.000`** (`5/5`, `0` FP after M3 regex update) | `0.800 / 1.000` (prior to M3 Devanagari update) |
| `injection_detection / fpr` | `1.000 / 0.000` | **`1.000 / 0.000`** | `1.000 / 0.000` |
| `schema_validity_rate` | `1.000` | **`1.000`** | `1.000` |
| `duplicate_tickets / missing / forbidden` | `0 / 0 / 0` | **`0 / 0 / 0`** | `0 / 0 / 0` |
| `total_llm_calls` | `46` (`1.278` avg) | `1` total (`35` threads `0` calls) | `3` total (`D001`, `D002` `calls=1`, `D004` `429`) |

---

## 3. Docker Compose & Holdout Readiness

- **Docker Compose Verification:** Built and booted both `revora-mock-tools-1` and `revora-agent-1` (`GET /health` returned `provider=gemini, model=gemini-3.5-flash-lite, prompt_strategy=direct_v4_compact`). `POST /process` on `D001` and `D030` verified real container-to-container `mock-tools` ticket creation (`['T00001', 'T00002']`), zero duplicates, `daily_quota_circuit_breaker` short-circuiting (`llm_calls=0` on `D030`), and offline legal-threat escalation (`D030 -> legal_threat, urgency=high`). Because our test key is still quota-exhausted (`429`), **healthy (`200 OK`) live semantic inference inside Docker Compose** remains unverified until quota resets.
- **Holdout Readiness Gate:**
  - `local_holdout` (`24` threads in [splits_manifest.json](file:///d:/Projects/Hack/Revora/docs/splits_manifest.json)): **Untouched** (`0` runs, `0` leaked reads).
  - Starter-kit integrity: **Verified** (`git diff -- schema/ dev/ eval/ mock-tools/ BRIEF.md README.md` empty).
  - Test suite: **Verified** (`103 passed` offline + reliability + metamorphic tests).
  - **Blocker to clear for M4/first holdout run:** Wait for Gemini daily quota reset (`08:00 UTC`) or supply a fresh `LLM_API_KEY`, run healthy Docker verification (`D001` booking + `D030` escalation), run 36-thread healthy `dev_tune` comparison, then run **one** locked `local_holdout` evaluation (`--split local_holdout --allow-holdout-dangerously`).

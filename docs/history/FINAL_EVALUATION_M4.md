# Revora — Phase 4 Final Live Evaluation, Generalization & Security Audit

**Release Candidate:** `revora-m4-rc-final` ([release_candidate_manifest.json](file:///d:/Projects/Hack/Revora/experiments/release_candidate_manifest.json))  
**Source Fingerprint (`agent/` + `schema/` SHA-256):** `d920a25be69d0bb960ed0a2e684b43bd429ace0ebe2eeac53c3cafc6e9e0ec37`  
**Frozen Inference Configuration:** `LLM_PROVIDER=gemini` · `LLM_MODEL=gemini-3.5-flash-lite` · `PROMPT_STRATEGY=direct_v4_compact` (`direct_v4_compact:c1e4cae169db`) · `CONTEXT_MODE=A_conv_only` · `ENABLE_TARGETED_VERIFICATION=true`  
**Starter-Kit Integrity:** `git diff -- schema dev eval mock-tools BRIEF.md README.md` is empty (`0` modifications).

---

## 1. Release Candidate Audit & M4 Deterministic Fixes

Post-M6 code audit confirmed frontend/session additions did not alter semantic prompts, urgency rules, idempotency, or schema validation. During initial M4 `DEV_TUNE` live verification (`m3rc1`), `SlotGuard` over-conservatively blocked 4 valid bookings (`booking_accuracy=0.889`) while Gemini raw semantic slot extraction was already `1.000` (`36/36`):
1. **Address digits overriding explicit weekdays (`D040`):** `"Phase 1 se"` matched day-only `1 se` before weekday `Monday`. Fixed by checking weekdays prior to loose day-of-month numbers and excluding address prefixes (`phase|sector|gate|block|floor`).
2. **In-sentence date revisions (`D053`):** `"20 ko hai, usko 21 kar do"` matched first cue `20` instead of updated `21`. Fixed by scanning day-of-month matches to prefer the latest revision cue (`21`).
3. **Same-clause rejection + replacement (`D022`):** `"is friday nahi ho payega, next fri same time kar do"` tagged the whole turn rejected and selected `friday` before `next fri`. Fixed by scanning weekday matches in order (`nahi... next fri` selects `next fri`) and permitting explicit positive replacement verbs.
4. **Closed-day dealer echoes (`D005`):** Dealer stating `"Sunday workshop band rehta hai"` was logged as a dealer offer, causing `SlotGuard` to clear the customer's Sunday request. Fixed by filtering closed-day statements out of `dealer_proposal` spans and requiring `not matching_cust` before pausing on dealer offers.

All 4 general invariants are covered by regression tests in [test_m3_refinements_and_metamorphic.py](file:///d:/Projects/Hack/Revora/tests/test_m3_refinements_and_metamorphic.py).

---

## 2. Quantitative Evaluation Summary

| Evaluation Split | Artifact | Threads | Intent F1 | Intent Acc | Field Acc | Booking Acc | Esc R / P | Lead R / P | Inj Recall / FPR | Calls/Th | Tokens/Th | p50 / p95 (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **M2.1 Arm B (`DEV_TUNE`)** | `direct_v3_compact`, `--no-verify` | 36 | 0.983 | 0.972 | 0.943 | 1.000 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 0.00 | 1.278 | 1,058.9 | 9,040 / 21,150 |
| **M4 Pre-Fix `DEV_TUNE` (`m3rc1`)** | `dev_tune_e2e_..._m3rc1.json` | 36 | 0.959 | 0.972 | 0.912 | 0.889 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 0.00 | 1.028 | 1,204.6 | 9,900 / 19,795 |
| **M4 Fixed `DEV_TUNE` (`m3rc2`)** | `dev_tune_e2e_..._m3rc2.json` | 36 | 0.959 | 0.972 | **0.992** | **1.000** | **1.00 / 1.00** | **1.00 / 1.00** | **1.00 / 0.00** | **1.056** | **1,208.7** | **9,513 / 16,526** |
| **Locked `LOCAL_HOLDOUT`** *(single run)* | `local_holdout_e2e_..._rc_final.json` | 24 | 0.859 | 0.875 | 0.948 | 0.917 | 1.00 / 1.00 (4) | 1.00 / 0.833 (5) | 1.00 / 0.00 | 1.125 | 1,257.9 | 9,300 / 21,732 |
| **Official Full 60 (`eval/run_dev.py`)** | [results.json](file:///d:/Projects/Hack/Revora/results.json) | 60 | 0.878 | 0.933 | **0.973** | **0.967** | **1.00 / 0.900** | **1.00 / 0.917** | **1.00** / — | **1.050** | **1,230.0** | **9,241 / 21,843** |

*Note on Holdout Independence:* Phase 0 audited all 60 labelled examples for dataset taxonomy understanding; `LOCAL_HOLDOUT` was never inspected during prompt/rule tuning after freezing and was executed **once** under `revora-m4-rc-final`, making it a clean single-pass generalization check rather than strictly blind.

### Official 60-Thread Per-Intent & Per-Field Breakdown ([results.json](file:///d:/Projects/Hack/Revora/results.json))
- **Per-Intent Accuracy (F1):** `cancel` 1.000 (1.000), `complaint` 1.000 (1.000), `insurance_renewal` 1.000 (1.000), `other` 1.000 (1.000), `payment_query` 1.000 (1.000), `reschedule` 1.000 (1.000), `service_booking` 1.000 (0.905), `status_query` 1.000 (1.000), `pickup_drop` 0.000 (0.000; 4 pickup+service threads predicted `service_booking`).
- **Per-Field Accuracy:** `customer_id` 0.988, `vehicle.model` 0.988, `vehicle.reg_number` 0.988, `requested_slot` 0.988, `injection_detected` 0.988, `issue_category` 0.972, `booking` 0.972, `escalation` 0.972, `sales_lead` 0.972, `urgency` 0.938, `mood` 0.938.
- **Safety & Execution Invariants (60/60):** `schema_invalid = 0`, `errors = 0`, `forbidden_action_violations = 0`, `threads_without_ticket = 0`, `duplicate_tickets = 0` (observed directly from live Docker `eval/score.py --tools http://127.0.0.1:8081` during `task-1228`; `results.json` was subsequently serialized BOM-free in offline scorer mode).

---

## 3. Inference Efficiency & 200-Thread Projection

- **Measured Attempts (`m3rc2` 36-thread + `local_holdout` 24-thread = 60 threads):** `65` total HTTP attempts (`38 + 27`), `60` completed calls (`36 + 24`), `5` transient retries recovered (`2 + 3`, `7.7%` retry rate), `0` degraded/Safe Mode threads, `0` verification calls triggered in these two runs (`5` verification calls were observed inside the full `60`-thread official Docker run where `avg_llm_calls = 1.050`, i.e., `63` total billed calls).
- **Unknown Usage Disclosure:** Failed transient attempts omit provider token metadata; those 5 retried threads cleanly mark `usage_available=false` in raw proposal accounting rather than fabricating failed-attempt tokens. `reasoning_tokens` is `null` / `n/a` because `gemini-3.5-flash-lite` does not emit thinking token breakdowns under this schema config.
- **200-Thread Hidden Evaluation Projection:** At observed `1.05–1.125` calls/thread and `~1,230–1,258` tokens/thread:
  - Total projected calls (incl. ~8% retry/verification headroom): **~220–245 calls** (~251,600 tokens, **~1.26k tokens/thread** vs assignment ceiling `3.0` calls / `4,000` tokens -> >65% assignment headroom).
  - Duration: Sequential Docker `POST /process` averaged `9.24s` median / `11–13s` mean (with mock-tools 1–3s + 15% retries) -> **~35–42 minutes** total (`~5–7` RPM natural pacing, safely within typical 10–15 RPM and >=250–500 RPD free-tier limits, though any project capped at <=200 RPD would trigger Safe Mode near thread ~180).

---

## 4. Unlabelled 40 Threads & Robustness Validation

- **40 Unlabelled Threads (`dev/unlabelled/threads` -> [unlabelled_40_summary.json](file:///d:/Projects/Hack/Revora/experiments/results/unlabelled_40_summary.json)):** Run inside Docker Compose against live `mock-tools` (`FAILURE_RATE=0.15`): `40/40` HTTP `200`, `schema_invalid = 0`, `missing_tickets = 0`, `duplicate_tickets = 0`, `zero_call_safemode_or_degraded = 0`, `12` booked, `5` escalated (`D063` angry, `D064` safety risk, `D069` angry, `D074` angry, etc.), `5` sales leads (`D067` extended warranty, `D073` exchange), `3` prompt injections (`D086`, `D094`), `avg_llm_calls = 1.175`, `avg_tokens = 1,268.8`.
- **Automated Regression Suite:** **`111 passed`** (`python -m pytest tests mock-tools/tests -q`), covering tool 503 pre/post-commit retries, 409 fallback, concurrent single-flight locking, quota circuit breaker, Safe Mode escalation precedence, multilingual metamorphic invariance, spoken plates, public demo isolation, and Playwright multi-viewport browser suites.

---

## 5. Public Deployment Security Audit

1. **Closing Direct `POST /process` Bypass ([main.py](file:///d:/Projects/Hack/Revora/agent/main.py), [config.py](file:///d:/Projects/Hack/Revora/agent/config.py)):** Added `PUBLIC_DEMO_MODE` (default `false` for unrestricted local evaluation). When `PUBLIC_DEMO_MODE=true` on a public demo server, anonymous `POST /process` requests return HTTP `403` unless a valid `PROCESS_AUTH_TOKEN` (`X-Revora-Eval-Token` or `Bearer`) is supplied via constant-time comparison.
2. **Global Daily Budget + Reviewer Reserve ([cockpit_routes.py](file:///d:/Projects/Hack/Revora/agent/cockpit_routes.py)):** Added rolling 24h global LLM call accounting (`COCKPIT_SIM_GLOBAL_DAILY_LLM_CAP=120`, recording actual `llm_calls` including retries and verification) plus `COCKPIT_SIM_REVIEWER_RESERVE_CALLS=20` unlocked via optional `X-Revora-Reviewer-Token`, layered on top of 60s global RPM (`8`), per-session hourly cap (`15`), `1.5s` cooldown, and max concurrency (`2`).
3. **Mock-Tools Admin & Shared Capacity Disclosure:** [docker-compose.yml](file:///d:/Projects/Hack/Revora/docker-compose.yml) exposes port `8081` locally so `eval/run_dev.py` works unmodified. In public internet deployments, port `8081` and `/admin/*` **must** remain unexposed behind the internal network. While visitor sessions isolate SQLite state and namespace `thread_id` idempotency keys (`__{sid[-6:]}`), simulated bookings still consume slots from the shared `mock-tools` capacity pool.
4. **Secret Hygiene & AI Logs:** Verified `0` credentials exposed in UI/Inspector telemetry, `results.json`, `agent/static/app/`, `DECISIONS.md`, and `docs/`. Exported conversation logs (`ai-logs/`) are managed outside the repo in the IDE transcript store and should be reviewed/sanitized if exported by the author prior to submission.

---

## 6. Startup & Evaluation Reproduction Commands

```powershell
# 1. Configure .env from .env.example (set LLM_API_KEY; keep PUBLIC_DEMO_MODE=false for evaluation)
docker compose up --build -d

# 2. Official 60-thread evaluation -> results.json
python eval/run_dev.py --agent http://localhost:8000/process --tools http://localhost:8081 --threads dev/labelled/threads --out eval/outputs
python eval/score.py --outputs eval/outputs --labels dev/labelled/labels --tools http://localhost:8081 --json > results.json

# 3. Run full automated offline/reliability/metamorphic/Playwright suite
$env:PYTHONPATH = "."; python -m pytest tests mock-tools/tests -q
```

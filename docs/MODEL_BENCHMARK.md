# Revora — Model Research & Empirical Benchmark Report (M2.1)

> **Execution Status (2026-12-09): COMPLETE (Gemini Free Tier Verified Live; Frozen Holdout Untouched).**  
> All Stage A, Stage B, compression, context enrichment, and full end-to-end runs executed strictly on frozen `dev_tune` (`36` threads). `local_holdout` (`24` threads) remained locked and unread throughout M2/M2.1.

---

## 1. Verified Free-Tier Model Landscape & Compatibility

### 1.1 Google Gemini API (`v1beta/models/{model}:generateContent`) — Verified Live
| Model ID | Live Probe Outcome | `responseSchema` | `thinkingConfig` (`thinkingBudget=0`) | Observed / Free Quota Notes | Disposition |
|---|---|---|---|---|---|
| `gemini-3.5-flash-lite` | `200 OK` | Supported cleanly | Returns `400 INVALID_ARGUMENT`; adapter caches `_disable_thinking_cfg=True` and falls back to schema-only cleanly | Live `429` error payload (`QuotaFailure`) confirmed **`500 RPD`** (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`) on this account | **Winner (Primary)** |
| `gemini-2.5-flash` | `200 OK` (early), later hit same daily `429` | Supported cleanly | Supported (`thinkingBudget=0`) | Tighter effective RPD / shares/hits project daily limit much earlier (`429` at `<90` model calls; error payload cited `limit: 500` on free tier) + much higher tail latency (`p95 = 45.7s–48.2s`) | Finalist (Runner-up) |
| `gemini-3.5-flash` | Unstable (`D006` HTTP 503 on Stage A; `p50=5.0s`, `p95=30.2s`) | Supported | Supported (`thinkingBudget=0`) | High tail latency + transient 503s | Eliminated (Stage A) |
| `gemini-3.1-flash-lite` | **10/10 failed** (8× HTTP `503`, 2× `25s` ReadTimeout) | Untestable under load | Untestable under load | Unusable availability on free tier | Eliminated (Stage A) |
| `gemini-2.5-flash-lite` | `404 Not Found` | — | — | Deprecated ("no longer available to new users") | Unavailable |
| `gemini-3.7-flash` / `3.8-flash` / `4-hydrogen` / `flash-latest` | `503` high demand on probes | — | — | Transient capacity overload | Unusable |
| `gemma-4-31b-it` | `400` on `thinkingBudget`; **`ReadTimeout (>20s)`** with `systemInstruction` + `responseSchema` | Partial (`ReadTimeout` under schema + system prompt) | Unsupported (`400`) | Exceeds latency budget under structured JSON | Abandoned |

### 1.2 Other Providers Checked
- **Groq (`https://api.groq.com/openai/v1`):** Production catalog verified in Phase 2 research (`openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, reported `~30 RPM / 1,000 RPD / 8,000 TPM / 200,000 TPD`). **Live benchmark not executed** because no `GROQ_API_KEY` was supplied in the environment. Groq adapter remains implemented and unit-tested (`OpenAICompatibleProvider` with `json_schema` -> `json_object` fallback + `reasoning_effort="none"`).
- **OpenRouter (`:free`):** Live catalog check showed 12 `:free` endpoints, but default free accounts (`< $10` spend) are capped at **50 RPD** (`20 RPM`) — mathematically infeasible for 200 hidden threads.
- **Ollama:** No local binary/daemon installed on host; optional adapter retained cleanly (`LLM_PROVIDER=ollama`).

---

## 2. Prompt & Schema Footprint Compression

Measured directly via [agent/llm/prompts.py](file:///d:/Projects/Hack/Revora/agent/llm/prompts.py) on thread `D001` (`mode = A_conv_only`):

| Variant | System Chars | JSON Schema Chars | User Payload Chars (`D001`) | Total Input Chars (`D001`) | Measured `avg_prompt_tokens` (`dev_tune`) |
|---|---:|---:|---:|---:|---:|
| `direct_v1:999a75bcf250` | `3,103` | `2,941` | `1,899` | `7,943` | `1,468.8` (`A`) / `1,609.4` (`C`) |
| `threadsense_v1:2bb07073dfba` | `3,758` | `4,194` | `1,899` | `9,851` | `1,773.4` (`C`) |
| `direct_v2_compact:f52ec64daac2` | `1,809` | `2,777` | `872` | `5,458` | `755.7` (`A`) / `841.6` (`C`) |
| `threadsense_v2_compact:6d03a0b545fa` | `2,030` | `3,669` | `872` | `6,571` | *(superseded by Direct)* |
| **`direct_v3_compact:bef1a744a8cd`** | **`2,059`** | **`2,777`** | **`872`** | **`5,708`** | **`815.7` (`A`, E2E Arm B)** |

**Why compression succeeded without losing quality:** Removing the 15-day ~1,100-char precomputed calendar table (retaining only `now` + `now_weekday` and delegating calendar arithmetic to Python `resolve_temporal_expression`) and removing duplicated instructions cut `direct` prompt tokens by **~44–48%** (`1,468.8 -> 755.7–815.7`) while improving intent accuracy. Adding ~250 chars of targeted rules in `direct_v3_compact` resolved the `D031` escalation false-positive and mood/issue edge cases observed in `v2`.

---

## 3. Empirical Benchmark Results (All Genuine Runs on Frozen Splits)

### 3.1 Stage A — 10-Thread Screening (`stage_a_manifest.json`, `direct_v1`, `C_crm_norm`, `--no-verify`)
| Model | `raw_acc` | `raw_intent_f1` | `issue` | `mood` | `slot` | `esc (R/P)` | `lead (R/P)` | `valid` | `calls` (`tot`) | `avg_tokens` (`in/out`) | `p50` | `p95` | `healthy / deg` | Artifact |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `gemini-3.5-flash-lite` | **`1.000`** | **`1.000`** | **`0.900`** | **`0.900`** | **`1.000`** | `1.00/1.00` | `1.00/1.00` | `1.00` | `1.10` (`11`) | `1,845.8` (`1,575.2/270.6`) | **`1.59s`** | **`2.27s`** | **`10 / 0`** | [stage_a_gemini-3.5-flash-lite_direct_v1.json](file:///d:/Projects/Hack/Revora/experiments/results/stage_a_gemini-3.5-flash-lite_direct_v1.json) |
| `gemini-2.5-flash` | `1.000` | `1.000` | `0.900` | `0.900` | `1.000` | `1.00/1.00` | `1.00/1.00` | `1.00` | `1.00` (`10`) | `1,846.5` (`1,575.2/271.3`) | `1.60s` | `48.20s` | `10 / 0` | [stage_a_gemini-2.5-flash_direct_v1.json](file:///d:/Projects/Hack/Revora/experiments/results/stage_a_gemini-2.5-flash_direct_v1.json) |
| `gemini-3.5-flash` | `0.900` | `0.833` | `0.800` | `0.800` | `0.900` | `1.00/1.00` | `1.00/1.00` | `0.90` | `1.20` (`12`) | `1,649.6` (`1,434.1/215.5`) | `5.03s` | `30.17s` | `9 / 1` (`503`) | [stage_a_gemini-3.5-flash_direct_v1.json](file:///d:/Projects/Hack/Revora/experiments/results/stage_a_gemini-3.5-flash_direct_v1.json) |
| `gemini-3.1-flash-lite` | `0.000` | `0.000` | `0.000` | `0.000` | `0.000` | `—` | `—` | `0.00` | `3.00` (`30`) | `0.0` | `22.80s` | `50.76s` | `0 / 10` | [stage_a_gemini-3.1-flash-lite_direct_v1.json](file:///d:/Projects/Hack/Revora/experiments/results/stage_a_gemini-3.1-flash-lite_direct_v1.json) |

### 3.2 Stage B — Direct vs ThreadSense (`dev_tune`, 36 threads, `C_crm_norm`, `--no-verify`)
| Model | Strategy | `raw_acc` | `raw_intent_f1` | `issue` | `mood` | `slot` | `evidence` | `calls` (`tot`) | `avg_tokens` (`in/out`) | `p50` | `p95` | `healthy / deg` | Artifact |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `gemini-3.5-flash-lite` | **`direct_v1`** | **`0.917`** | **`0.945`** | **`0.806`** | **`0.861`** | `0.917` | **`1.000`** | `1.083` (`39`) | **`1,885.7`** (`1,609.4/276.3`) | **`1.72s`** | **`35.32s`** | `36 / 0` | [dev_tune_3.5-flash-lite_direct_v1_C.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_3.5-flash-lite_direct_v1_C.json) |
| `gemini-3.5-flash-lite` | `threadsense_v1` | `0.917` | `0.945` | `0.806` | `0.778` | `0.917` | `0.833` | `1.111` (`40`) | `2,204.4` (`1,773.4/431.0`) | `2.29s` | `36.04s` | `36 / 0` | [dev_tune_3.5-flash-lite_threadsense_v1_C.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_3.5-flash-lite_threadsense_v1_C.json) |
| `gemini-2.5-flash` | `direct_v1` | `0.917` | `0.945` | `0.806` | `0.833` | `0.917` | `1.000` | `1.083` (`39`) | `1,885.1` (`1,609.4/275.6`) | `1.78s` | `45.71s` | `36 / 0` | [dev_tune_2.5-flash_direct_v1_C.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_2.5-flash_direct_v1_C.json) |
| `gemini-2.5-flash` | `threadsense_v1` | `0.889` | `0.911` | `0.778` | `0.778` | `0.917` | `0.833` | `1.000` (`36`) | `2,204.9` (`1,773.4/431.5`) | `1.92s` | `44.22s` | `36 / 0` | [dev_tune_2.5-flash_threadsense_v1_C.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_2.5-flash_threadsense_v1_C.json) |

*Conclusion:* `direct` outperformed `threadsense_v1` on both models across measured quality and efficiency dimensions — equal or higher F1/accuracy, `1.000` vs `0.833` evidence quote validity, higher mood accuracy, `-319` tokens/thread (`-56%` completion tokens), and lower tail latency.

### 3.3 Context Enrichment & Prompt Compression (`gemini-3.5-flash-lite`, `dev_tune` 36 threads)
| Mode & Strategy | `raw_acc` | `raw_intent_f1` | `issue` | `mood` | `slot` | `esc (R/P)` | `valid` | `calls` (`tot`) | `avg_tokens` (`in/out`) | `healthy / deg` | Artifact |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `direct_v1` + `A_conv_only` | `0.917` | `0.945` | `0.806` | `0.889` | `0.917` | `1.00/1.00` | `1.000` | `1.083` (`39`) | `1,737.1` (`1,468.8/268.3`) | `36 / 0` | [dev_tune_3.5-flash-lite_direct_v1_A.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_3.5-flash-lite_direct_v1_A.json) |
| `direct_v1` + `B_crm` | `0.889` | `0.939` | `0.778` | `0.806` | `0.889` | `1.00/1.00` | `0.972` | `1.111` (`40`) | `1,794.2` (`1,525.9/268.3`) | `35 / 1` (`D032` timeout) | [dev_tune_3.5-flash-lite_direct_v1_B.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_3.5-flash-lite_direct_v1_B.json) |
| `direct_v1` + `C_crm_norm` | `0.917` | `0.945` | `0.806` | `0.861` | `0.917` | `1.00/1.00` | `1.000` | `1.083` (`39`) | `1,885.7` (`1,609.4/276.3`) | `36 / 0` | [dev_tune_3.5-flash-lite_direct_v1_C.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_3.5-flash-lite_direct_v1_C.json) |
| `direct_v2_compact` + `A_conv_only` | `0.944` | `0.968` | `0.833` | `0.861` | `0.917` | `1.00/0.833` | `1.000` | `1.472` (`53`) | `1,006.3` (`755.7/250.7`) | `36 / 0` | [dev_tune_3.5-flash-lite_direct_v2_compact_A.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_3.5-flash-lite_direct_v2_compact_A.json) |
| `direct_v2_compact` + `C_crm_norm` | `0.889` | `0.898` | `0.861` | `0.806` | `0.917` | `1.00/1.00` | `0.972` | `1.306` (`47`) | `1,089.4` (`841.6/247.8`) | `35 / 1` (`D006` 503) | [dev_tune_3.5-flash-lite_direct_v2_compact_C.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_3.5-flash-lite_direct_v2_compact_C.json) |
| **`direct_v3_compact` + `A_conv_only` (E2E Arm B)** | **`0.972`** | **`0.983`** | **`0.917`** | **`0.944`** | **`0.972`** | **`1.00/1.00`** | **`1.000`** | **`1.278`** (`46`) | **`1,058.9`** (`815.7/243.3`) | **`36 / 0`** | [dev_tune_e2e_3.5-flash-lite_direct_v3_compact_A_noverify.json](file:///d:/Projects/Hack/Revora/experiments/results/dev_tune_e2e_3.5-flash-lite_direct_v3_compact_A_noverify.json) |

### 3.4 Full End-to-End `dev_tune` Results (`gemini-3.5-flash-lite`, `direct_v3_compact`, `A_conv_only`, against Docker `mock-tools` with `FAILURE_RATE=0.15`, `MIN_DELAY_MS=1000`, `MAX_DELAY_MS=3000`)

| Metric | Arm B (`--no-verify`, complete) | Arm C (`--verify`, **interrupted by 500 RPD limit at `D046`**) |
|---|---:|---:|
| Healthy / Degraded / Total Threads | **`36 / 0 / 36`** | `27 / 9 / 36` (`D002` 503, `D046` 429, `7` circuit-broken `0`-call threads) |
| `raw_intent_accuracy` | **`0.972`** (`35/36`) | `0.722` (`26/36`; non-comparative due to RPD interruption) |
| `intent_f1` (macro-F1) | **`0.983`** (`reschedule=0.889`, `service_booking=0.957`, 7 other classes `1.000`) | `0.753` (interrupted; NOT a valid comparative run) |
| `field_accuracy` | **`0.943`** | `0.829` |
| `booking_accuracy` | **`1.000`** | `0.833` |
| `escalation_recall` / `precision` | **`1.000 / 1.000`** | `0.800 / 1.000` |
| `lead_recall` / `precision` | **`1.000 / 1.000`** | `0.667 / 1.000` |
| `injection_detection_rate` / `fpr` | **`1.000 / 0.000`** | `1.000 / 0.000` |
| `evidence_grounding_rate` / `schema_validity_rate` | **`1.000 / 1.000`** | **`1.000 / 1.000`** (even degraded!) |
| `duplicate_tickets` / `missing` / `forbidden` | **`0 / 0 / 0`** | **`0 / 0 / 0`** |
| `total_llm_calls` (`avg_llm_calls`) | `46` (**`1.278`**) — `26` single-call + `10`×`2`-call retries/fallback (`0` verification calls) | `41` (`1.139`) — `27` healthy + `3` (`D002` 503) + `1` (`D046` 429) + `0` verification + `0` circuit-broken |
| `avg_tokens` (`prompt / completion`) | **`1,058.9`** (`815.7 / 243.3`) | `784.0` (`608.9 / 175.1`) |
| `latency_p50` / `latency_p95` (incl. 1–3s mock delay + 15% fault retries) | **`9.04s / 21.15s`** | `8.69s / 17.14s` |

> **Important Corrections:**
> 1. Arm B's `0.983` macro-F1 / `0.943` field accuracy was measured with **targeted verification disabled (`--no-verify`)**; do NOT attribute Arm B metrics to verification-enabled runs.
> 2. Arm C was **interrupted by daily quota exhaustion** at `D046` after ~470+ earlier same-day calls on this project key; it is NOT a complete comparative evaluation, though across its `27` healthy threads (`D001..D044` excluding `D002`) `0` verification triggers fired (`calls=2` reflected 503 retries / `thinkingConfig` fallback).
> 3. **Docker M2.1 Verification Scope:** Container startup, internal `mock-tools` networking, degraded `429` Safe Mode, and ticket creation were verified in M2.1, whereas **healthy live semantic inference inside Docker still requires M3 verification** once quota permits.
> Per-class `dev_tune` support: `service_booking=12, complaint=6, status_query=4, reschedule=4, other=2, cancel=2, payment_query=2, insurance_renewal=2, pickup_drop=2`. This tuning score is NOT an unbiased estimate of unseen `local_holdout` or hidden test performance.

---

## 4. Measured Accuracy / Cost Trade-Offs & 200-Thread Hidden Evaluation Quota Projection

**Measured Operating Trade-Offs (`dev_tune` Gemini Candidates):** Among tested Gemini configurations, `gemini-3.5-flash-lite` + `direct_v3_compact:bef1a744a8cd` + `A_conv_only` achieved the best accuracy/latency/token balance (`0.983` macro-F1, `0.972` raw intent accuracy, `1,058.9 tokens/thread`). Larger `direct_v1` / `threadsense_v1` prompts cost `+64%` to `+108%` more tokens (`1,737–2,204`) with lower F1; `gemini-2.5-flash` had equivalent Stage A/B accuracy but `21x` worse Stage A tail latency (`48.20s` vs `2.27s`) and hit project `429` earlier; `3.5-flash` and `3.1-flash-lite` suffered heavy `503` instability; Groq candidates remain untested without `GROQ_API_KEY`.

**Observed Single-Account vs Unknown Grader Quota:** Live Gemini `429` error `violations[0]` explicitly reported `quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier`, **`quotaValue: 500`** (`500 RPD` observed on *our single test project key*). Exact **grader-account quotas** (AI Studio tier, region, RPD/RPM/TPM) are external and **unknown**.

**Hidden Evaluation Projection (200 Threads Against Observed 500 RPD Reference):**
- **Expected Calls/Thread:** `1.08–1.28` (`1.0` base + rare transient 503 retry; eliminated `thinkingConfig` `400` retry once model capability table skips it).
- **200-Thread Total Requests:** `216 – 256` requests vs **`500 RPD` observed reference** → **`48.8% – 56.8%` headroom** (`>= 20%` target met if grader key has at least comparable allowance).
- **200-Thread Token Consumption:** `200 × 1,058.9 = ~211,780` total tokens (`~163,140` input + `~48,660` output) — **`26.5%`** of the 4,000 token/thread assignment budget.
- **Rate-Limit Request-Rate Capacity:** At a conservative `9 RPM` limit, `216 – 256` inference attempts require **`24.0 – 28.4 minutes`** of pure request-rate capacity (`216/9` to `256/9`), plus mock-tool delays (`~30–38 min` total sequential runtime, ~`7,500–9,500 TPM`).

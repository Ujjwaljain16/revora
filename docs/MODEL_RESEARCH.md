# Revora — Free Model Research & Inference Budget Analysis

> **Status:** Updated in Phase 1 prior to Milestone 1/2 (see [DESIGN_CORRECTIONS.md](file:///d:/Projects/Hack/Revora/docs/DESIGN_CORRECTIONS.md)).  
> **Verification Rule:** No model is selected yet. Free-tier catalogs and account-specific RPM/RPD/TPM/TPD quotas shift dynamically and **must be verified against live accounts during Milestone 2**.

---

## 1. Grader Environment Contract

Per [BRIEF.md](file:///d:/Projects/Hack/Revora/BRIEF.md#L50) and [docker-compose.yml](file:///d:/Projects/Hack/Revora/docker-compose.yml#L18-L21):
- The container reads `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, and `MOCK_TOOLS_URL`.
- During hidden evaluation (~200 threads), the grader supplies **one** provider key for the chosen model.
- **Design Consequence:** Revora must operate reliably on a single free-tier credential while maintaining **>= 20% safety headroom** below relevant provider quotas.

---

## 2. Current Free-Tier Provider Catalogs (Verified via Web Search, 2026-12-09)

> *Note:* Web search reflects public documentation as of 2026-12-09; exact live availability and per-project caps must be queried directly from provider APIs/dashboards in M2.

### 2.1 Google Gemini API (AI Studio Free Tier)
- **Quota Scope:** Enforced per Google Cloud project across RPM, TPM, and RPD (resets midnight PT). Dynamic per-project limits apply.
- **Current Catalog Findings (2026-12-09):**
  - Older **Gemini 2.5 Pro / 2.5 Flash** models have largely transitioned toward deprecated or restricted access.
  - Current free-tier candidates reported in documentation include **Gemini 3.8 Flash**, **Gemini 3.6 Flash**, **Gemini 3.5 Flash-Lite**, **Gemini 3.1 Flash-Lite**, and **Gemini 4 Hydrogen** (exact free RPD/TPM caps per model require live AI Studio project inspection!).
  - **Open Gemma models on Gemini API (`Gemma 3` / `Gemma 4`):** Reported typical free limits of **30 RPM**, **15,000 TPM**, **14,400 RPD** (lower TPM, very high RPD).
- **Important Caveat:** Any thinking/reasoning-enabled Gemini model can emit hidden/internal reasoning tokens counted in output usage unless thinking budget is explicitly bounded or disabled (`thinking_budget=0` / low effort where supported).

### 2.2 Groq Free Tier (`console.groq.com`)
- **Quota Scope:** Organization-wide, first-hit enforcement across RPM, RPD, TPM, and **TPD**.
- **Current Catalog Findings (2026-12-09):**
  - Older Llama 3.1/3.3 models (`llama-3.1-8b-instant`, `llama-3.3-70b-versatile`) and `llama-4-scout` / `qwen3-32b` have been deprecated or transitioned in Groq's current production docs.
  - Current featured production models include:
    - **`openai/gpt-oss-120b`**: Reported free-tier baseline ~**30 RPM, 1,000 RPD, 8,000 TPM, 200,000 TPD** (reasoning model, 131K context).
    - **`openai/gpt-oss-20b`**: Reported free-tier baseline ~**30 RPM, 1,000 RPD, 8,000 TPM, 200,000 TPD**.
    - **`qwen/qwen3.8-27b`**: Multimodal/text model supporting tunable reasoning effort (`none`, `low`, `medium`, `high`), function calling, and 131K context; reported free baseline ~**30 RPM, 1,000 RPD, 8,000 TPM, 200,000 TPD** *(must verify exact live caps via Groq console/headers in M2)*.
    - **`openai/gpt-oss-safeguard-20b`**: Reported ~**3 RPM, 1,000 RPD, 2,000 TPM, 200,000 TPD** (too tight on TPM/RPM for primary extraction).

### 2.3 OpenRouter `:free` & Local Ollama
- **OpenRouter `:free`:** 20 RPM; **50 RPD** for accounts with `< $10` lifetime credit purchase (`1,000 RPD` after `$10`). Free catalog rotates frequently. Unsuitable as primary single-key grader provider due to the 50 RPD default cap.
- **Ollama (RTX 3050 6 GB VRAM):** `qwen3:4b` (~2.5–3 GB `Q4_K_M`), `qwen3:8b` / `qwen2.5:7b` (~5.0–5.2 GB, tight KV cache), `gemma3:4b` (~3–4 GB). Useful for zero-quota local experimentation; must never be a grading dependency.

---

## 3. Corrected Inference Budget Analysis (With Headroom)

### 3.1 Realistic Token Accounting per Thread
Every thread consumes tokens across five components (none can be omitted from quota math):
1. **System instructions + compact JSON schema overhead:** ~`450 – 650` prompt tokens.
2. **Serialized thread + reconciled CRM context:**
   - Average raw thread text = `264.2` chars (~`80–120` tokens, higher for Devanagari); max observed = `557` chars (`D025`) / `12` msgs (`D052`).
   - Reconciled customer/vehicle/job/slot hints + JSON wrapper = ~`180 – 300` prompt tokens.
3. **Structured completion payload:** ~`160 – 250` output tokens.
4. **Reasoning / thinking tokens (if enabled on reasoning models like `gpt-oss` or thinking Flash):** `0` when disabled (`none`/`0`), or `+150 – 600+` tokens if left at medium/default!
5. **Retries & targeted verification overhead (`~5–10%` of threads):** Adds `+10% – 15%` amortized calls and tokens across a run.

**Realistic Total per Thread (Amortized, `avg_llm_calls = 1.08–1.12`):**
- **Non-reasoning / thinking-off compact configuration:** `~950 – 1,250` tokens/thread (`~1,100` midpoint).
- **Reasoning-enabled (`low` effort) configuration:** `~1,300 – 1,800` tokens/thread.

### 3.2 Corrected Quota Feasibility & 20% Headroom Check

> **Correction Note:** An earlier draft erroneously suggested `1,300` tokens/thread fits a `200,000` TPD cap for `200` threads. In fact, `200 × 1,300 = 260,000 tokens`, exceeding `200,000 TPD` by **30%** before any headroom!

Applying a mandatory **>= 20% safety headroom** rule (max usable budget = `80%` of nominal cap):

| Workload | Threads | Amortized Calls (`×1.10`) | Est. Tokens (`@1,150/thread`, non-thinking) | Est. Tokens (`@1,500/thread`, low reasoning) | Safe against `200K TPD` (80% = `160K`)? | Safe against `250 RPD` (80% = `200` calls)? | Safe against `1,000 RPD` (80% = `800` calls)? |
|---|---:|---:|---:|---:|---|---|---|
| **Dev Tune** | 36 | ~40 | ~41.4K | ~54.0K | **YES** (26–34%) | **YES** (20%) | **YES** (5%) |
| **Dev Full** | 60 | ~66 | ~69.0K | ~90.0K | **YES** (43–56%) | **YES** (33%) | **YES** (8%) |
| **Hidden Eval** | 200 | ~220 | ~230.0K | ~300.0K | **NO** (`144–188%` of 160K safe cap; even without headroom, >200K!) | **NO** (`110%` of 200 safe cap) | **YES** (28%) |
| **Daily Prod** | 300+ | ~330+ | ~345.0K+ | ~450.0K+ | **NO** | **NO** | **YES** (41%) |

### 3.3 Critical Architectural Takeaways from Corrected Math
1. **A `200,000 TPD` cap cannot support 200 hidden threads at `1,150+` tokens/thread.** To fit inside `160,000` usable tokens (20% headroom on 200K TPD) across 200 threads, total amortized usage must be **`<= 800 tokens/thread`** — requiring extreme prompt minimization, `reasoning=none/0`, and near-zero 2nd calls (`~1.02` avg calls), **or** selecting a provider/model whose free tier is NOT bottlenecked at 200K TPD (e.g., Gemini API Flash/Flash-Lite variants with high TPM/TPD or higher-TPD models verified live).
2. **A `250 RPD` cap cannot safely support `1.10` calls/thread on 200 threads** with 20% headroom (`220 > 200`). Any model capped at ~250 RPD would require either `<= 1.00` calls/thread (zero retries/verification margin) or selecting a model with higher RPD (`500–1,000+ RPD`, e.g., Flash-Lite / Gemma / Groq 1K RPD if TPD fits).
3. **Conclusion:** No model is selected before Milestone 2. In M2, we will query live account quotas directly and benchmark both token-compact prompts (`<= 800 tokens/thread` feasibility) and high-TPD Gemini/Flash-Lite/Gemma/Groq candidates on `DEV_TUNE`.

---

## 4. Milestone 2 Benchmark Protocol (No Model Selected Yet)

When entering M2:
1. Query live `/models` and account quota headers/dashboards for Google AI Studio (`gemini-3.x` / `flash-lite` / `gemma-3` / `gemma-4` / active Flash variants) and Groq (`openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` with `reasoning=none/low`).
2. Run all active candidates on the frozen **36-thread `DEV_TUNE` split** with identical `mock-tools` state (`FAILURE_RATE=0, MIN_DELAY_MS=0` for LLM isolation, followed by `0.15` stress).
3. Record measured metrics (zero fabricated numbers): `intent_f1`, `field_accuracy`, `escalation_recall`, `lead_precision/recall`, `injection_detection_rate`, `schema_invalid` rate, `avg_llm_calls`, actual `prompt_tokens + completion_tokens + reasoning_tokens`, `% of live RPD & TPD` projected to 200 threads, `latency_p50/p95`, and `429` count.
4. Select the final `(LLM_PROVIDER, LLM_MODEL)` only after verifying both accuracy and `>= 20%` quota headroom for a 200-thread single-key evaluation run.

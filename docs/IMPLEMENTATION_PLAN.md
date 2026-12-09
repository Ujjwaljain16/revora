# Revora — Phased Implementation & Deployment Plan

> **Status:** Updated in Phase 1 (see [DESIGN_CORRECTIONS.md](file:///d:/Projects/Hack/Revora/docs/DESIGN_CORRECTIONS.md)).  
> **Zero-Cost Guarantee:** All development, testing, LLM inference, and public demo hosting target **$0 (₹0)** without mandatory paid tiers. All numeric quality thresholds below are **target goals**, not measured achievements.

---

## 1. Deployment Architecture & Zero-Cost Feasibility

1. **Evaluator Local Environment (`docker compose up`):**
   - Runs `mock-tools` (`:8081`) + `agent` (`:8000`) locally.
   - Grader injects `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `MOCK_TOOLS_URL=http://mock-tools:8081`.
   - Zero dependency on external servers we control beyond the configured free LLM API.
2. **Public Live URL (`/` landing + `/app` cockpit + `POST /process`):**
   - Unified Dockerized FastAPI service (`<= 250 MB` slim image, `< 120 MB` RAM for Render's 512 MB free tier, 15-min spin-down, 60–90s cold start).
   - Uses `DEMO_EMBEDDED_TOOLS=true` only on the public demo deployment so `/` and `/app` operate self-contained without a second paid container, while local `docker compose up` uses `MOCK_TOOLS_URL=http://mock-tools:8081`.

---

## 2. Prioritized Execution Roadmap

### P0 — Essential Core Functionality

| Milestone | Scope | Target Acceptance Criteria (Goals) | Testing Requirements | Est. Effort |
|---|---|---|---|---|
| **M1: Deterministic Foundation & Reliability Core** | FastAPI app (`POST /process`, `GET /health`), env config, `Dockerfile`, `docker-compose.yml` `agent` service, `.env.example`, Pydantic models + strict `thread.schema.json`/`ticket.schema.json` validation, monotonic deadline `RequestContext` (`108s` budget, `>=18s` commit reserve), resilient `mock-tools` client (one key per logical thread, `409` same-key fallback, immutable retry payloads, replay-conflict handling), multi-signal identity reconciliation (`6` states), spoken-plate normalizer, IST temporal resolver, conservative injection scanner, Flight Recorder, and injectable semantic extractor stub. | `docker compose up` starts both services; `/health` responds; schema contracts preserved; zero calls to `/admin/*` or `customers.json`; all reliability, reconciliation, plate, temporal, injection, deadline, and Flight Recorder tests pass. *(Stub output is NOT reported as model accuracy.)* | Extensive pytest suite against mocked HTTP + real `mock-tools` (forced `before`/`after` 503, replay 503, timeout after commit, `409` same-key fallback, replay conflict, concurrent identical & competing requests, server reset while agent running, deadline exhaustion). | ~5–6 hrs |
| **M2: Provider Adapter & Model Benchmark** | Unified provider client (Gemini / Groq / OpenRouter / Ollama) with token-bucket RPM/TPM pacing & `429` backoff; `ThreadSense` single-pass proposal prompt; live verification of current free-tier catalogs & quotas; benchmark shortlist on frozen `dev_tune` (36 threads). | Measured comparison table on `dev_tune` including reasoning/retry tokens and `>= 20%` quota headroom projection for 200 threads; `duplicate_tickets == 0`; `schema_invalid == 0`. | Automated benchmark script logging per-class support counts, risk-coverage metrics, latency, `429`s, and exact token/call usage from identical initial `mock-tools` state. | ~4–5 hrs |
| **M3: Policy Integration, Targeted Verification & Holdout Gate** | Integrate chosen model with ActionGuard disambiguation, evidence provenance offsets, selective 2nd-pass verification, and `needs_human` gating; evaluate once on frozen `local_holdout` (24 threads) + full 60 dev + 40 unlabelled stress. | Target goals: `intent_f1 >= 0.90`, `field_accuracy >= 0.92`, `escalation_recall == 1.00`, `injection_detection_rate == 1.00`, `duplicate_tickets == 0`, `threads_without_ticket == 0`, `forbidden_action_violations == 0`, `schema_invalid == 0`. | Full `eval/run_dev.py` + `eval/score.py` with `FAILURE_RATE=0.15`; 40 unlabelled stress & spot-audit checks. | ~4–5 hrs |

### P1 — Evaluation Rigor & Product Experience

| Milestone | Scope | Target Acceptance Criteria | Testing Requirements | Est. Effort |
|---|---|---|---|---|
| **M4: Metamorphic, Adversarial & Ablation Suite** | Automated `M1`–`M10` metamorphic suite + 4-tier ablation (`A -> B -> C -> D`) from identical reset `mock-tools` state + honest `results.json`. | All metamorphic invariants pass; ablation empirically quantifies each component; `results.json` matches exact `score.py --json` output. | Automated pytest metamorphic suite + saved ablation outputs. | ~3–4 hrs |
| **M5: Service Advisor Cockpit (`/app`) & SQLite Audit Store** | Lightweight SQLite persistence using M1 Flight Recorder sink interface; "Workshop Daylight" `/app` UI (5 triage queues, inline highlighted evidence, change-history strip, nearby slot alternatives + language-matched draft replies, keyboard shortcuts `J/K/H/S/I`, collapsible Engineering Inspector drawer). | Clean workflow for nontechnical advisor at 1366×768; zero AI jargon in default view; Evidence + ProofTrace + retries accessible in 1 click. | API + browser UI/keyboard verification tests. | ~6–8 hrs |
| **M6: Landing Page (`/`) & Signature Live Demo** | Outcome-focused dealership landing page at `/` (no fabricated testimonials/stats) + `"Try Revora Live"` interactive simulator with IP rate limiting and quota protection. | Clean static load, live `POST /process` execution with visible Advisor Card + ProofTrace receipt, safe quota fallback. | End-to-end browser & rate-limiter verification. | ~4–5 hrs |

### P2 — Deployment & Submission Polish

| Milestone | Scope | Target Acceptance Criteria | Testing Requirements | Est. Effort |
|---|---|---|---|---|
| **M7: Hosting, `DECISIONS.md` & Clean-Room Audit** | Render free deployment, 1-page `DECISIONS.md`, organized `ai-logs/`, clean-room `docker compose up --build` verification. | Public live URL serves `/`, `/app`, `/process`; local clean clone passes `eval/run_dev.py` + `eval/score.py`. | Clean-room Docker Compose + `run_dev.py` + `score.py`. | ~3–4 hrs |

# Revora

**Every conversation drives opportunity.**

Revora turns multilingual Indian automotive service conversations (English, Hindi Devanagari, Hinglish, and voice-note transcripts) into schema-valid dealership tickets, authorized capacity bookings, immediate risk escalations, and evidence-backed sales leads—paired with a **Service Advisor Cockpit** and live product experience.

> **Live Demo:** **[Landing Page (`/`)](https://revora-3h1y.onrender.com/)** · **[Advisor Cockpit (`/app`)](https://revora-3h1y.onrender.com/app)** · **[Health Check (`/health`)](https://revora-3h1y.onrender.com/health)**  
> *(Hosted on Render Free Tier with `PUBLIC_DEMO_MODE=true`—allow ~30–40s on cold wake-up after 15 min idle; container restarts reset ephemeral demo SQLite state. Advisor routes require `ADVISOR_AUTH_TOKEN`. Use mock customer details only.)*

---

## Product Preview

| Flagship Landing Page (`/`) | Evidence Lens & Escalation Triage (`/app`) | Appointment Recovery Workspace (`/app`) |
|---|---|---|
| ![Revora Landing Hero](docs/screenshots/landing_desktop_hero.png) | ![Revora Cockpit Evidence Lens](docs/screenshots/cockpit_1366x768_escalation_evidence.png) | ![Revora Cockpit Slot Recovery](docs/screenshots/cockpit_1366x768_recovery_slots.png) |

---

## Architecture Overview

Revora separates **semantic understanding** (bounded LLM extraction) from **deterministic policy & side-effect execution** (`ActionGuard`), ensuring an uncertain, injected, or degraded model response can never book an unauthorized slot or lose an acknowledged ticket:

```
Thread (WhatsApp/SMS, EN/HI/Hinglish)
  │
  ▼
[1] Deterministic Pre-Checks
    • Prompt-injection scanner (spans flagged, legitimate text preserved)
    • Spoken Indian registration plate normalizer + customer/vehicle lookup reconciliation
    • Chronological ordering + relative/Hindi date anchor resolution against thread.now
  │
  ▼
[2] Bounded Intelligence Engine (Gemini 3.5 Flash-Lite · direct_v6_compact · A_conv_only)
    • Compact single-pass SemanticProposal extraction (JSON schema constrained)
    • Conditional targeted verification on high-risk cues or slot ambiguity
    • DailyQuotaCircuitBreaker + multilingual Safe Mode detector on 429/outage
  │
  ▼
[3] ActionGuard + SlotGuard (Deterministic Execution Boundary)
    • Positive authorization gate: customer-turn date + window support required
    • Escalation precedence: legal_threat > safety_risk > angry (overrides booking)
    • Single deterministic idempotency key per thread across retries & 409 slot-full fallbacks
    • Authoritative replay reconciliation + Flight Recorder evidence offset grounding
  │
  ├──▶ Mock Tool Server (customer_lookup, slot_availability, create_ticket)
  └──▶ Durable Observability: CockpitStore (SQLite) + JsonlExecutionReceiptSink + AttemptLedger
```

---

## Key Engineering Highlights

- **Multilingual & Noisy-Channel Comprehension:** Handles code-switched Hinglish (`"kal parso"`, `"Tuesday nahi Thursday"`), Hindi Devanagari, voice-note transcripts, spoken plates (`"KA zero five AB one two three four"`), and multi-channel WhatsApp/SMS identity resolution.
- **Zero Unauthorized Bookings by Construction:** Slots are checked and reserved only when `ActionGuard` and `SlotGuard` confirm active, non-withdrawn, non-deadline customer intent for both date and time window. Ambiguous or closed-day requests map cleanly to `awaiting_customer` with advisor slot recovery.
- **Exact Idempotency & Fault Survival:** Survives the mock server's 15% failure rate and 1–3s delays using a single thread-scoped idempotency key (`503`/timeout retries keep the immutable payload; definitive `409 slot_full` falls back cleanly with `slot_id=null` on the same key). Post-commit failures recover via authoritative replay checks without creating duplicate tickets.
- **Free-Tier Efficiency & Hardened Safe Mode:** Uses **~1.08 LLM calls** and **~1,444 tokens/thread** on average (well under the `<= 3` calls and `<= 4,000` tokens target), enforces atomic pre-network SQLite attempt budgets in public mode, and trips cleanly to Safe Mode with deterministic escalation/identity preservation during provider outages.
- **UI-Decoupled Durable Evidence:** Separates mutable cockpit UI state (`CockpitStore`) from append-only `JsonlExecutionReceiptSink` receipts and SQLite `provider_attempts` lifecycle accounting, backed by an explicit evidence completeness gate (`scripts/supplementary_metrics.py`).
- **Workshop Daylight Cockpit (`/app`):** Built in React + TypeScript for `1366×768` dealership screens with action-first queues, clickable **Evidence Lens** highlighting exact customer quotes, on-demand slot recovery, human handover, Opportunity Radar, and isolated visitor demo sessions.

---

## Evaluation & Verification Summary

### 1. Official 60-Thread Repeat Evaluation ([`results.json`](results.json))
Measured on the full `dev/labelled/` dataset (`FAILURE_RATE=0.15`, `1–3s` delay, `SEED=42`, tool checking enabled, `0` skipped threads; repeat evaluation on the development set, not an independent holdout):

| Metric | Measured Result | Target / Constraint |
|---|---:|---|
| **Intent macro-F1** | **0.9609** | — |
| **Strict field accuracy** *(no abstention credit)* | **0.9682** | — |
| **Official scorer field accuracy** | **0.8539** | — |
| **Booking accuracy** | **0.9167** | — |
| **Legitimate bookings executed** | **17 / 21** (`0` unauthorized) | 0 unauthorized |
| **Escalation precision / recall** | **1.0000 / 1.0000** | 1.0 recall |
| **Sales lead precision / recall** | **0.9091 / 0.9091** | — |
| **Pickup/drop intent F1** | **0.8889** | — |
| **Prompt injection detection rate** | **1.0000** | — |
| **Duplicate / missing tickets** | **0 / 0** | 0 duplicates |
| **Schema-valid responses** | **60 / 60** | 100% valid |
| **Avg LLM calls / known tokens per thread** | **1.0833 / 1,444.1** | `<= 3` calls / `<= 4,000` tokens |

*Transparency note:* Historical RC4 retained only `7/60` live Flight Recorder cockpit snapshots due to concurrent host SQLite polling across a bind mount; the persistent attempt ledger confirmed `65` total HTTP attempts across the 60 threads ([accounting reconciliation](docs/verification/final-evaluation-rc4/official/accounting-reconciliation.json)). That trace-persistence defect was subsequently reproduced offline and fixed with durable receipts, attempt lifecycle tracking, and an evidence completeness gate ([details](docs/FINAL_EVALUATION.md)).

### 2. Automated Verification Suite
| Check | Scope | Result | Reference |
|---|---|---|---|
| **Full pytest & Playwright suite** | Backend, policies, persistence faults, API, browser UI, mock-tools | **269 passed** *(verified suite)* | [`docs/RELEASE_VERIFICATION.md`](docs/RELEASE_VERIFICATION.md) |
| **Reliability Lab** | Adversarial semantic proposals vs live mock-tools (`0/5` unsafe, `5/5` valid) | **15 / 15 passed** | [`scripts/run_reliability_lab.py`](scripts/run_reliability_lab.py) |
| **66-thread Docker stress & restart** | Concurrent HTTP polling, `0.20` fault rate, post-commit replay, Safe Mode | **66 / 66** snapshots & receipts (`68/68` attempts reconciled) | [`docs/verification/rc41-stress-test.json`](docs/verification/rc41-stress-test.json) |
| **Container & clean-snapshot builds** | Evaluation & public overlays, auth enforcement, isolated fresh build | **Passed** (`0` leaked secrets) | [`docs/RUNBOOK.md`](docs/RUNBOOK.md) |

---

## Quickstart (Local Docker Compose)

Requirements: **Docker Compose v2.24.4+** (and Node 22 / Python 3.11+ only if running local dev tools outside Docker).

```powershell
Copy-Item .env.example .env
# Edit .env and set LLM_API_KEY=<your_gemini_api_key>  (or LLM_PROVIDER=stub for offline mode)
docker compose up --build -d
```

- **Landing page:** `http://127.0.0.1:8000/`
- **Advisor cockpit:** `http://127.0.0.1:8000/app`
- **Agent endpoint:** `POST http://127.0.0.1:8000/process`
- **Mock tools:** `http://127.0.0.1:8081`

### Run the Official Evaluator & Scorer
```powershell
python eval/run_dev.py --agent http://127.0.0.1:8000/process --tools http://127.0.0.1:8081 --threads dev/labelled/threads --out eval/outputs
python eval/score.py --outputs eval/outputs --labels dev/labelled/labels --tools http://127.0.0.1:8081 --json
```
*(Run `score.py` before resetting or restarting `mock-tools` so `tools_checked=true` and `duplicate_tickets` are measured directly against live ticket state.)*

### Run Verification Tests Locally
```powershell
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
npm --prefix frontend ci
npm --prefix frontend run build
python -m pytest tests mock-tools/tests -q
python -m scripts.run_reliability_lab
```

### Public Deployment Overlays
- **Multi-container VPS / Docker host (durable `/app/data` + HTTPS proxy):** uses [`docker-compose.public.yml`](docker-compose.public.yml) with required `PROCESS_AUTH_TOKEN` and `ADVISOR_AUTH_TOKEN` (disables public `/process` and hides `mock-tools`). See [`docs/RUNBOOK.md`](docs/RUNBOOK.md).
- **Single-container Render Blueprint:** [`render.yaml`](render.yaml) + [`Dockerfile.render`](Dockerfile.render) + [`deploy/start_single.py`](deploy/start_single.py) runs `mock-tools` privately on loopback `127.0.0.1:8081` alongside the hardened public agent.

---

## Submission Guide & Repository Map

| Artifact | Purpose |
|---|---|
| [`agent/`](agent/) | FastAPI service, ActionGuard pipeline, Gemini/Groq adapters, Cockpit store, Flight Recorder & Attempt Ledger |
| [`frontend/`](frontend/) | Vite + React + TypeScript Landing Page (`/`) and Workshop Daylight Cockpit (`/app`) |
| [`results.json`](results.json) | Unmodified official scorer output (`tools_checked: true`) |
| [`DECISIONS.md`](DECISIONS.md) | Architecture, model selection, quota handling, and limitation summary |
| [`ai-logs/`](ai-logs/) | Sanitized Antigravity ([`antigravity_session_sanitized.jsonl`](ai-logs/antigravity_session_sanitized.jsonl)) & Codex transcripts with [`manifest.json`](ai-logs/manifest.json) |
| [`docs/FINAL_EVALUATION.md`](docs/FINAL_EVALUATION.md) | Full evaluation metrics, per-intent breakdown, and RC4.1 observability closure |
| [`docs/RELEASE_VERIFICATION.md`](docs/RELEASE_VERIFICATION.md) | Hardened test, Reliability Lab, container, and audit receipts |
| [`schema/`](schema/), [`dev/`](dev/), [`eval/`](eval/), [`mock-tools/`](mock-tools/) | Original starter-kit contracts, datasets, evaluator, and mock tools (kept unmodified) |

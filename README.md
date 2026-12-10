# Revora

A multilingual service desk agent and advisor cockpit for dealership conversations in English, Hindi and Hinglish. Revora extracts structured tickets, books authorized service slots, escalates urgent cases and identifies sales opportunities with quoted evidence.

**Live:** [Landing page](https://revora-3h1y.onrender.com/) · [Advisor cockpit](https://revora-3h1y.onrender.com/app) · [Health](https://revora-3h1y.onrender.com/health)

**Reviewer guide:** [Decisions](DECISIONS.md) · [Official results](results.json) · [Evaluation provenance](docs/FINAL_EVALUATION.md) · [Verification](docs/RELEASE_VERIFICATION.md) · [AI logs](ai-logs/README.md). Public routes were checked successfully without inference; see [live check](docs/audit/submission-live-check.json). Advisor records require advisor sign-in; no credentials are published. Use synthetic details only. The free Render demo uses ephemeral storage and may lose records/budget history when its instance is replaced.

**Release status:** RC5 has completed independent engineering hardening and is ready for final evaluation. The final audit documents have uncommitted changes; another session pushed the application and hosting files. Historical official RC4 results below remain unchanged and include only 7/60 retained traces; current RC5 verification separately retains 64/64 Docker traces and passes a two-call healthy Gemini smoke. See the [audit report](docs/INDEPENDENT_AUDIT_REMEDIATION.md) and [exact verification/fingerprint](docs/RELEASE_VERIFICATION.md).

## Start locally

Requirements: Docker with Compose v2.24.4 or later. Copy `.env.example` to `.env` and set `LLM_API_KEY` locally. The evaluated configuration uses Gemini `gemini-3.5-flash-lite` with compact V6 extraction; keys are never bundled.

```sh
cp .env.example .env
# Edit .env and set LLM_API_KEY, then:
docker compose up --build -d
```

- Landing page: http://127.0.0.1:8000/
- Advisor cockpit: http://127.0.0.1:8000/app
- Agent contract: `POST /process`, using the unchanged supplied schemas.
- Local mock tools: http://127.0.0.1:8081

Use `LLM_PROVIDER=stub` for offline demonstrations; stub responses do not measure model accuracy. Local evaluation endpoints bind to localhost. For public hosting, use the authenticated public overlay, HTTPS and durable storage described in the [runbook](docs/RUNBOOK.md). No public deployment is included in this change.

## Historical RC4 measured results

These are the genuine unchanged historical RC4 scorer results from a **repeat evaluation** of the supplied 60-thread set. They are not an independent holdout result.

| Metric | Result |
|---|---:|
| Intent macro-F1 | 0.9609 |
| Field accuracy / strict accuracy without abstention credit | 0.8539 / 0.9682 |
| Pickup/drop F1 | 0.8889 |
| Booking accuracy | 0.9167 |
| Legitimate bookings executed | 17/21 |
| Unauthorized reservations / duplicate tickets / missing tickets | 0 / 0 / 0 |
| Schema-valid responses | 60/60 |
| Average reported LLM calls / known tokens | 1.0833 / 1444.1 |

The persistent ledger measured 65 official provider attempts. Missing traces prevent a complete retry/verification breakdown. Failed-attempt token consumption may be unavailable. See the [full evaluation report](docs/FINAL_EVALUATION.md), [root scorer output](results.json) and [accounting reconciliation](docs/verification/final-evaluation-rc4/official/accounting-reconciliation.json).

## Verification

```sh
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
npm --prefix frontend ci
npm --prefix frontend run build
python -m pytest tests mock-tools/tests -q
python -m scripts.run_reliability_lab --out docs/audit/reliability-lab-reproduction.json
python -m scripts.freeze_release --verify
```

The current audited source passed **269 tests**, including regression/browser and original mock-tool tests, the frontend production build, isolated Docker security/persistence checks and a fresh source-only Docker build. Reliability Lab checks actual mock-server tickets and capacity: five unsafe cases produced zero reservations, and five legitimate cases produced five reservations. Seven selected mutations were detected. These finite scenario sets are not universal safety guarantees. Historical RC4 official metrics above remain separate from current RC5 verification.

Run the original evaluator and actual-tool scorer against the same live mock state:

```sh
python eval/run_dev.py --agent http://127.0.0.1:8000/process --tools http://127.0.0.1:8081 --threads dev/labelled/threads --out eval/outputs
python eval/score.py --outputs eval/outputs --labels dev/labelled/labels --tools http://127.0.0.1:8081 --json
```

Do not reset the mock server between evaluation and scoring. Live runs consume provider quota; the [runbook](docs/RUNBOOK.md) explains repeat-run naming, budgets and reproduction commands.

## Submission guide

- [Assignment](BRIEF.md) and unchanged contracts in `schema/`, `dev/`, `eval/` and `mock-tools/`.
- [Engineering decisions](DECISIONS.md), [audit reconciliation](docs/RELEASE_RECONCILIATION.md) and [security audit](docs/RELEASE_SECURITY_AUDIT.md).
- [Release manifest](experiments/release_candidate_manifest.json), [genuine sanitized AI logs](ai-logs/README.md) and [screenshots](docs/screenshots/).
- [Cockpit contract](docs/COCKPIT_CONTRACT.md) and [design system](docs/DESIGN_SYSTEM.md).

The model proposes semantics; `agent/pipeline/` independently authorizes and executes tool actions with idempotent ticket creation. `agent/cockpit_store.py` stores advisor records, `frontend/` serves the landing and cockpit, and `scripts/` contains reproducible verification tooling. Historical evaluation artifacts remain clearly identified under `experiments/results/`, `docs/history/` and `docs/verification/`.

The historical official RC4 fingerprint is `e682a7d43ada298a39cc158fbda0caa8cb11ac4f720aff853f93e041e0ce6d78` (118 inputs). The current RC5 audited fingerprint is `b9b520f09ff09cd500dfb58188b1b57c08c9a595402a578dd7e1aee112343103` (134 inputs); its full-suite and build evidence is in [release verification](docs/RELEASE_VERIFICATION.md). The newly added free Render profile uses ephemeral storage and does not pass the persistent-budget/history gate.

> Current RC5 audit: [verification and reproduction](RELEASE_VERIFICATION.md). No official evaluation or public deployment is authorized during this audit phase. The commands below describe later authorized operations and historical RC4 runs; use a new run name and appropriate approval. Collect traces by authenticated HTTP; never open a container SQLite/WAL database from the host.

# Revora release runbook

Use Python 3.11+ for local tooling, Node 22/npm for frontend work, and Docker Compose v2.24.4+ (the public overlay uses Compose reset tags). The verified image uses Python 3.12. Exact runtime versions and image ID are in `docs/verification/image-runtime.json`.

## Fresh checkout

On a fresh checkout only, copy `.env.example` to `.env`, then put the Gemini free-tier key into `LLM_API_KEY`. Keep credentials out of chat, source control, logs and frontend variables. The selected model is `gemini-3.5-flash-lite`; the selected prompt is `direct_v6_compact`, with conversation-only context and targeted verification. A new key in the same provider project does not grant additional project quota.

```powershell
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
npm --prefix frontend ci
npm --prefix frontend run build
docker compose up --build -d
```

Local landing: `http://127.0.0.1:8000/`. Advisor cockpit: `/app`. Mock tools: `http://127.0.0.1:8081`. Local evaluation mode deliberately allows the original `/process` contract without authentication or public-demo limits. Set `LLM_PROVIDER=stub` explicitly for offline integration work; it is not an accuracy-evaluation model.

For a source-only build without local `.env` or `node_modules`:

```powershell
python -m scripts.verify_clean_snapshot
```

This builds a fresh snapshot of the fingerprinted working-tree inputs. A literal fresh Git clone of the authorized submission commit was also verified: the fingerprint matched and both Docker images built without local credentials/dependencies. Receipts are in `verification/submission-clean-clone.json`. The user subsequently authorized one atomic commit and push; deployment remains a separate action.

## Reliability Lab and offline verification

```powershell
python -m scripts.run_reliability_lab
python -m pytest tests/test_audit_regressions.py tests/test_release_hardening.py tests/test_reliability_lab.py -q
python -m pytest tests/test_audit_browser.py tests/test_cockpit_playwright.py tests/test_landing_playwright.py -q
python -m pytest -q
python -m scripts.verify_containers
python -m scripts.check_release_integrity
python -m scripts.freeze_release --verify
```

The Lab deliberately supplies incorrect semantic proposals to the real unchanged in-process mock server. Its receipt includes actual ticket rows and capacity deltas. Read both unsafe-action prevention and legitimate-booking execution, with explicit denominators. A returned `needs_human` flag alone is not proof of safety.

The browser tests reorder fetch responses, isolate note drafts, verify reset and empty/failed availability refreshes, and select the correct repeated quote after astral emoji offsets. Existing Playwright tests refresh `docs/screenshots/` for desktop and mobile views. They use controlled extractors and consume no Gemini quota.

## Official evaluation

The original evaluator and scorer remain unchanged:

```powershell
python eval/run_dev.py --agent http://127.0.0.1:8000/process --tools http://127.0.0.1:8081 --threads dev/labelled/threads --out eval/outputs
python eval/score.py --outputs eval/outputs --labels dev/labelled/labels --tools http://127.0.0.1:8081 --json
```

The scorer must receive `--tools` while that exact run's mock server still retains its state. Do not reset/restart tools between evaluation and scoring. Verify `tools_checked=true` and a measured (non-null) `duplicate_tickets`. Preserve scorer stdout byte-for-byte as the root `results.json`; do not add or repair scorer fields manually. In PowerShell, avoid encoding-changing redirection when copying JSON; `scripts/final_evaluation.py` captures UTF-8 output and copies the exact scorer bytes.

The final verification runner performs healthy DEV_TUNE first, then a single official full-set **repeat** evaluation. The full 60-thread set was evaluated previously; it is not an independent holdout. Its Docker server uses the original 15% mock failure rate and 1–3-second delays, with seed 42. The runner preserves raw outputs, original commands, tool state, cockpit/Flight Recorder receipts, original scorer stdout, supplementary strict metrics, and the exact evaluated manifest.

```powershell
python -m scripts.final_evaluation --strategy direct_v6_compact --run-name final-evaluation-rc4 --attempt-cap 240
```

This command refuses to overwrite an existing final-evaluation directory or silently reuse a verification cockpit DB. For an explicitly approved repeat, choose a new `--run-name` and preserve all earlier output directories and the shared `data/final_release/inference_attempts.db` ledger; never delete budget history to evade provider restrictions. Historical results and all failed/partial runs must remain identifiable. The shared verification attempt ledger covers the pickup A/B work and final stages, with a ceiling of 240 total attempts (104 were already consumed before RC4; the ledger was retained) for this verification window. Public deployment budgets are separate from this verification control and from provider project quota.

Provider remaining quota cannot be inferred from a healthy response. Check the applicable project in AI Studio. If quota is insufficient, stop and label the candidate awaiting final evaluation; do not substitute historical measurements or cycle keys to bypass project limits. The grader's project quota is unknown. A 245-attempt projection against 250 RPD leaves only 2% headroom.

## Public deployment configuration — after user approval

```powershell
docker compose -f docker-compose.yml -f docker-compose.public.yml up --build -d
```

Before running this, set distinct long `PROCESS_AUTH_TOKEN` and `ADVISOR_AUTH_TOKEN` secrets through the hosting environment. A reviewer token is optional. Use HTTPS and durable `/app/data` storage for cockpit records and the attempt ledger. Public mode fails closed without required settings; anonymous `/process` is forbidden and mock-tools has no published port. Advisor sign-in uses a signed HttpOnly cookie (Secure in public mode); visitor cookies never grant advisor privileges.

The supplied tool server keeps reservations and idempotency history in memory. A persistent cockpit record is historical evidence, not proof that a reservation survived a mock restart. Stored reservations require revalidation; no cancellation/reschedule tool capability is invented. Named volume deletion or ephemeral hosting storage loss also loses budget/history; use the lifecycle policy in `RELEASE_SECURITY_AUDIT.md`.

## Genuine AI logs

`ai-logs/` contains sanitized exports of accessible Antigravity and project-matching Codex transcripts, with source/export hashes and record counts in `ai-logs/manifest.json`. No conversations or milestone summaries were fabricated. Refresh the active session's trailing export after the final reply:

```powershell
python -m scripts.export_release_logs
python -m scripts.check_release_integrity
```

Transcript sources are machine-local and are never modified. If running elsewhere, preserve the genuine included exports; do not invent replacement conversations. Exporting later events changes the logs' provenance manifest, not the frozen application fingerprint.

# RC5 release verification

**Healthy official repeat evaluation complete.** Root results.json measures the frozen current RC5 source, not its historical parent. Full class-level metrics, method, usage limitations and scorer provenance: [FINAL_EVALUATION.md](FINAL_EVALUATION.md).

Source SHA-256: `b9b520f09ff09cd500dfb58188b1b57c08c9a595402a578dd7e1aee112343103` across 134 inputs. Exact evaluated source hashes are preserved in verification/final-evaluation-rc5-resumed/evaluated-manifest.json. No application code changed during or after evaluation.

| Metric | Measured result |
|---|---:|
| Intent macro-F1 | 0.9478 |
| Field accuracy (official) | 0.8392 |
| Strict field accuracy without abstention credit | 0.9682 |
| Booking accuracy (official) | 0.9167 |
| Legitimate booking coverage | 17/21 |
| Unauthorized reservations | 0 |
| Escalation precision / recall | 1.0000 / 1.0000 |
| Sales lead precision / recall | 1.0000 / 0.9091 |
| Duplicate / missing tickets | 0 / 0 |
| Schema-valid responses | 60/60 |
| Average LLM calls / known tokens | 1.0167 / 1425.8667 |
| Latency p50 / p95 (ms) | 10114 / 20062 |
| Actual official provider attempts | 61 |
| Flight Recorder coverage | 60/60 |

The prior engineering audit passed 269 tests (including browsers/original mock tools), seven targeted mutations and 15/15 Reliability Lab cases. Lab legitimate coverage is 5/5 and unsafe reservations 0/5. Seeded multilingual/concurrency/retention checks passed. The frontend production build and fresh source-only build passed. Two earlier healthy Gemini smoke calls and 64/64 offline Docker trace/restart checks remain separately labelled integration evidence.

Evidence: audit/frozen-tests.txt, audit/mutations/results.json, audit/reliability-lab-release.json, audit/runtime-release/results.json, audit/containers-release/containers.json, audit/clean-frozen/clean-snapshot.json, audit/live-smoke/, and [current official run](verification/final-evaluation-rc5-resumed/). The older audit-only verification report is preserved under history/RELEASE_VERIFICATION_BEFORE_RC5_REPEAT.md.

## Reproduce engineering checks

```sh
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
npm --prefix frontend ci
npm --prefix frontend run build
python -m pytest tests mock-tools/tests -q
python -m scripts.freeze_release --verify
python -m scripts.run_reliability_lab --out docs/audit/reliability-lab-reproduction.json
python -m scripts.verify_audit_runtime --run-name runtime-reproduction
python -m scripts.verify_containers --out-dir docs/audit/containers-reproduction
python -m scripts.verify_clean_snapshot --out-dir docs/audit/clean-reproduction
```

Use fresh output names and preserve earlier receipts. Run the mutation script in a disposable source copy because its output directory is fixed. Docker checks require Linux containers; never open a live container WAL database from the Windows host. Current-candidate source-only reproducibility is verified; final documentation commits are separate from the evaluated application fingerprint.

## Evaluation population and deployment boundaries

The shared verification ledger contains DEV_TUNE and official attempts. The original combined export is retained; the official ledger population is selected by exact execution-receipt correlation IDs and checked against every provider attempt ID. No scorer value is changed. See status.json and the preserved combined ledger.

This run is explicitly a repeat, not a new holdout. Resumed DEV uses 28 prior healthy same-source proposals and eight new inferences; all actual tools are replayed. The official evaluator/scorer uses 60 entirely fresh model runs. The first 29 attempts remain charged to the cumulative cap. Failed-attempt tokens may be unavailable; no fabricated zero usage is inserted. Root results exactly matches genuine scorer stdout, while supplementary metrics remain separate. A new live run requires applicable quota authorization and must account for previous ledger consumption.

The supplied Render URL has passed anonymous live health and browser-render checks at / and /app without inference. That check does not establish hosted model accuracy or persistent storage. The free Render blueprint keeps state under /tmp and cannot preserve budgets/history after instance replacement; the native-volume Compose profile is the verified persistent topology. Real-world ownership authentication, cancellation and permanent-outage recovery remain outside the mock-tool contract.

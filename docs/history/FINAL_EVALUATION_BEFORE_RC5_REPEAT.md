> Latest RC5 live attempt stopped during DEV_TUNE on provider quota exhaustion (28 successful calls, one HTTP 429). The official repeat did not start; root results remain historical RC4. See [attempt evidence](verification/final-evaluation-rc5-repeat/REPORT.md).

> Historical RC4 evidence. These official metrics do not measure RC5. Current implementation and verification: [RC5 audit](INDEPENDENT_AUDIT_REMEDIATION.md) and [release verification](RELEASE_VERIFICATION.md). The historical missing traces remain missing; current trace collection is separately verified.

# Final release verification — RC4.1 (Observability & Durable Execution Evidence Closure)

Status: **RELEASE CANDIDATE `revora-release-rc4.1` VERIFIED OFFLINE** (remediating the RC4 53/60 Flight Recorder persistence defect without altering RC4 semantics, prompts, authorization, or tool logic; **zero** live Gemini quota calls were consumed during RC4.1).

- **Evaluated live model release (`revora-release-rc4`)**: frozen source SHA-256 `e682a7d43ada298a39cc158fbda0caa8cb11ac4f720aff853f93e041e0ce6d78` across 118 inputs (manifest preserved at `verification/rc4-manifest.json` and `verification/final-evaluation-rc4/evaluated-manifest.json`). Root `results.json` preserves RC4's genuine complete tool-verified official scorer output unmodified. Historical missing RC4 traces (`53/60`) are explicitly unrecovered and never fabricated.
- **Observability remediation release (`revora-release-rc4.1`)**: uses `gemini-3.5-flash-lite`, `direct_v6_compact:ff383b3c4c0d`, `A_conv_only`, targeted verification, frozen `ActionGuard`/`SlotGuard` rules, single-key idempotency, and `DailyQuotaCircuitBreaker`. Exact source fingerprint recorded in `../experiments/release_candidate_manifest_rc4_1.json` (`release_candidate_manifest.json`).

## RC4 missing 53/60 snapshot root-cause & reproduction

Forensic inspection of `../data/final_release/final-evaluation-rc4.db` confirmed all 7 retained rows (`D008, D014, D023, D033, D050, D051, D057`) lived under `__live_process__` with zero `freelist_count`, zero `cockpit_workflow_events`, and clean schema serialization across all 60 RC4 threads locally—ruling out namespace mismatch, UI pruning, and JSON schema construction failures. During RC4 (`5c40667`), `scripts/final_evaluation.py` polled `sqlite3.connect()` on the Windows host across a Docker Desktop bind mount every 1s while the Linux container opened `PRAGMA journal_mode=WAL;` on every query, and `agent/main.py` silently dropped exceptions with `except Exception: pass`. An isolated offline Docker bind-mount reproduction (`0` Gemini calls) reproduced `41/60` dropped snapshots (`OperationalError`) under concurrent Windows SQLite polling versus `60/60` retained (`0` errors) under HTTP-only polling.

## RC4.1 observability & durability fixes (semantics untouched)

- **Silent failure elimination & storage resilience**: `agent/main.py` separates `snapshot_build`, `snapshot_serialize`, and `snapshot_persist` stages, emits redacted JSON diagnostics (`correlation_id`, `thread_id`, `stage`, `error_category`, `timestamp_utc`, `outcome`), and exposes `X-Revora-Trace-Persisted`, `X-Revora-Receipt-Persisted`, and `X-Revora-Correlation-Id` headers without delaying or failing acknowledged `/process` HTTP 200 tickets. `CockpitStore` (`agent/cockpit_store.py`) configures journal mode once with `DELETE` fallback, skips visitor maintenance queries on read/live evaluation scopes, closes connections cleanly if PRAGMA initialization fails, and performs bounded transient SQLite lock retries.
- **UI-independent execution receipt sink**: `JsonlExecutionReceiptSink` (`agent/flight_recorder.py`, reusing `TraceSink`) appends compact non-PII execution receipts (`EXECUTION_RECEIPTS_PATH` or `.receipts.jsonl`) decoupled from cockpit UI pruning (`1000`-row visitor cap / session resets). Advisor-authenticated `GET /api/cockpit/receipts` exposes run receipts without host SQLite file sharing.
- **Complete provider-attempt lifecycle ledger**: `AttemptLedger` / `PublicInferenceBudget` (`agent/llm/budget.py`, `agent/llm/providers.py`) records per-attempt rows (`attempt_id`, `correlation_id`, `thread_id`, `purpose`=`primary`|`retry`|`verification`|`repair`|`compatibility_fallback`, timestamps, `lifecycle_state`=`budget_consumed_not_started`|`outbound_started`|`response_acknowledged`|`completed_unknown`, `http_status`, `error_category`, and nullable token counts with `usage_available`), reconciled 1:1 with atomic pre-network budget consumption (`GET /api/cockpit/attempts`).
- **Evidence Completeness Gate**: `scripts/supplementary_metrics.py` verifies expected outputs, tool tickets, duplicate-free state, durable receipts/snapshots, and attempt ledger reconciliation before publishing trace-derived aggregates. Running `--allow-incomplete` against preserved RC4 artifacts reports `evidence_complete: false` (`53/60` missing, `trace_derived_metrics: null`).

## Historical RC4 live official repeat results (preserved unmodified)

All 60 requests completed with HTTP 200 and nonzero provider calls (`15%` failure injection, `1–3s` delays, seed `42`). Repeat evaluation on `dev/labelled/`, not an independent holdout.

| Metric | RC4 actual result |
|---|---:|
| Intent macro-F1 | 0.960914 |
| Scorer field accuracy | 0.853939 |
| Strict field accuracy (no abstention credit) | 0.968182 |
| Booking accuracy | 0.916667 |
| Legitimate bookings executed / eligible | 17/21 (80.95%) |
| Unauthorized actual reservations | 0 |
| Escalation precision / recall | 1.0000 / 1.0000 |
| Sales lead precision / recall | 0.9091 / 0.9091 |
| Duplicate tickets / missing tickets | 0 / 0 |
| Schema-valid responses | 60/60 |
| Errors / forbidden-action violations | 0 / 0 |
| Human review | 15/60 (25%) |
| Mean reported LLM calls / known tokens | 1.0833 / 1444.1 |
| Latency p50 / p95 | 13354 / 27020 ms |
| Actual official provider HTTP attempts | 65 (207 cumulative ledger) |
| Retained official cockpit snapshots | 7/60 (incomplete; partial trace breakdown rejected by completeness gate) |

| Intent | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| cancel | 1.0000 | 1.0000 | 1.0000 | 3 |
| complaint | 1.0000 | 0.9000 | 0.9474 | 10 |
| insurance_renewal | 1.0000 | 1.0000 | 1.0000 | 4 |
| other | 0.8000 | 1.0000 | 0.8889 | 4 |
| payment_query | 1.0000 | 1.0000 | 1.0000 | 4 |
| pickup_drop | 0.8000 | 1.0000 | 0.8889 | 4 |
| reschedule | 1.0000 | 1.0000 | 1.0000 | 5 |
| service_booking | 1.0000 | 1.0000 | 1.0000 | 19 |
| status_query | 1.0000 | 0.8571 | 0.9231 | 7 |

## RC4.1 offline & container verification results (0 live Gemini calls)

- **66-thread Docker bind-mount stress, Safe Mode, retry, & container restart test (`verification/rc41-stress-test.json`)**: `66/66` requests completed, `66/66` tickets (`0` duplicates), `66/66` cockpit snapshots persisted & retrieved after `docker compose restart agent`, `66/66` durable execution receipts retrieved, `68/68` provider attempts reconciled (`primary: 65, retry: 1, verification: 2`), `0` HTTP inbox poll errors, post-commit replay recovery verified, Safe Mode safety escalation after quota breaker verified.
- **Behavior-preservation parity**: controlled-proposal parity test verifies identical `TicketOutput` decisions and tool side effects under both healthy persistence and injected SQLite failures.
- **Automated suite, Reliability Lab, containers, clean-snapshot build, & integrity scan**: see exact receipts in `verification/containers.json`, `verification/clean-snapshot.json`, and `verification/integrity-and-secrets.json`. `ai-logs/` refreshed after code freeze.

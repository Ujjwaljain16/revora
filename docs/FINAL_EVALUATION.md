# Final RC5 official repeat evaluation

**Completed healthy repeat evaluation of all 60 supplied threads.** This is not an independent holdout. No individual full-set failures were inspected to tune this implementation. The supplied evaluator, scorer, labels, schemas and mock tools remain unchanged.

Candidate: revora-release-rc5-audit. Source SHA-256: `b9b520f09ff09cd500dfb58188b1b57c08c9a595402a578dd7e1aee112343103` (134 inputs). Gemini gemini-3.5-flash-lite; direct_v6_compact:ff383b3c4c0d; A_conv_only; targeted verification enabled; configured 6 RPM. The exact evaluated manifest is preserved in [the run](verification/final-evaluation-rc5-resumed/evaluated-manifest.json).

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

## Per-class results

| Intent | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| cancel | 1.0000 | 1.0000 | 1.0000 | 3 |
| complaint | 1.0000 | 0.9000 | 0.9474 | 10 |
| insurance_renewal | 1.0000 | 1.0000 | 1.0000 | 4 |
| other | 0.8000 | 1.0000 | 0.8889 | 4 |
| payment_query | 1.0000 | 1.0000 | 1.0000 | 4 |
| pickup_drop | 0.8000 | 1.0000 | 0.8889 | 4 |
| reschedule | 0.8333 | 1.0000 | 0.9091 | 5 |
| service_booking | 1.0000 | 0.9474 | 0.9730 | 19 |
| status_query | 1.0000 | 0.8571 | 0.9231 | 7 |

## Method and provenance

The first attempt stopped after 28 healthy DEV responses and one quota-exhausted HTTP 429. After the user updated the key, DEV was resumed using those 28 genuine same-source proposals plus eight fresh inferences, replaying actual tools for all 36 threads. This is explicitly resumed DEV coverage, not 36 new inference calls. All 60 official threads then used fresh normal inference without a proposal cache. The original cumulative 128-attempt ledger, including the first 29 attempts, was retained. DEV macro-F1: 0.982823; field accuracy: 0.878283; degraded requests: 0; forbidden actions: 0. DEV quality metrics combine 28 genuine prior healthy proposals and eight fresh inferences; current DEV efficiency counts only its new calls. Official metrics above are entirely fresh inference and distinct from earlier offline replay.

Actual mock tools used the supplied 15% failure rate, 1–3 second delays and seed 42. Official scoring ran with --tools against the same authoritative tool state before shutdown. Duplicate and missing ticket counts are measured, not null. Healthy inference was required; degraded HTTP 200 did not qualify. All 60 outputs have durable receipts and cockpit snapshots. The supplementary completeness gate passed.

The shared verification ledger contains DEV_TUNE and official attempts. The original combined export is retained; the official ledger population is selected by exact execution-receipt correlation IDs and checked against every provider attempt ID. No scorer value is changed. See status.json and the preserved combined ledger.

Root results.json is byte-for-byte genuine [official scorer stdout](verification/final-evaluation-rc5-resumed/official/scorer-stdout.json), SHA-256 `e511d87708a67a5060a5f5cc2d2d40fec61ee6b6bfa3f42a5a66a622aefc0ad8`. Historical RC4 results remain in experiments/results/historical-before-rc5-repeat/results.json and their original run directory. No historical numbers were relabelled as RC5.

## Usage and limitations

The run was authorized for at most 128 actual provider attempts across DEV and official stages. Official attempts: 61; unsuccessful official attempts: 1; verification attempts: 0. Threads with unavailable failed-attempt token accounting: 1. Known tokens are reported honestly; a provider failure without usage metadata cannot be assigned zero consumption. Remaining provider project quota is not programmatically available. The deployed demo may share that quota.

These measurements establish observed accuracy, not perfect semantics. The mock contract lacks cancellation/atomic rescheduling and loses authoritative state on restart. Free Render storage remains ephemeral; persistent-history guarantees apply to the verified native-volume Compose profile. No additional model tuning or inference was performed after observing these aggregate results.

## Reproduction

Actual commands and run controls are preserved in [commands.json](verification/final-evaluation-rc5-resumed/commands.json). The resumed run used `python docs/audit/resume_rc5_evaluation.py`, which calls the unchanged evaluation runner with its cumulative 128-attempt ledger. The wrapper and accounting-reconciliation hashes are preserved in evaluation-orchestration.json. Existing run names refuse overwrite. A new repeat needs explicit quota authorization, a fresh run name and a cumulative daily cap accounting for prior shared-ledger usage. Never delete ledger history or rotate keys to evade project limits.

If the shared DEV+official population triggers the wrapper's completeness check, run `python docs/audit/reconcile_rc5_evaluation.py docs/verification/<new-run-name>` after the unchanged official scorer finishes. This preserves the raw combined ledger, requires exact attempt-ID equality, re-runs the completeness gate and copies unchanged scorer bytes only on success. It makes no provider requests.

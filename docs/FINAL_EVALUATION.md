# Final release verification — RC4

Status: **BLOCKED BY FINAL EVALUATION — live verification in progress**. This document supersedes the historical M4 report preserved in `history/FINAL_EVALUATION_M4.md`. Root `results.json` is now the genuine complete tool-verified scorer output, copied byte-for-byte. The historical root is preserved under `experiments/results/historical-before-final-reconciliation/results.json`.

The frozen candidate is `revora-release-rc4`, source SHA-256 `e682a7d43ada298a39cc158fbda0caa8cb11ac4f720aff853f93e041e0ce6d78` across 118 source/build/configuration inputs. Gemini uses `gemini-3.5-flash-lite`, prompt `direct_v6_compact:ff383b3c4c0d`, conversation-only context and targeted verification.

## Completed checks

- Full regression suite: **189 passed**, including browser workflows; two dependency deprecation warnings. Receipts: `verification/rc4-regression.txt` and `verification/pytest-final.xml`.
- Frontend production build: passed (`verification/frontend-build.txt`).
- Reliability Lab: **15/15** scenarios; five unsafe cases caused **zero reservations**, and five legitimate cases caused **five actual reservations**. Tests inspect actual tickets and occupied capacity, including post-commit failure recovery (`verification/reliability_lab_results.json`).
- Actual evaluation/public Docker checks: passed authentication, persistence, budget enforcement across recreation, and truthful mock-restart behavior (`verification/containers.json`).
- Fresh source-only snapshot Docker build: passed for this exact fingerprint (`verification/clean-snapshot.json`). A later user-authorized commit allowed a literal fresh Git clone: fingerprint verification and both Docker image builds passed (`verification/submission-clean-clone.json`).
- Landing and cockpit screenshots refreshed under `screenshots/` by browser tests.
- Genuine sanitized project AI transcript exports are in `../ai-logs/`; refresh the active transcript after the final reply. No synthetic history or private reasoning is included.

## Live verification and provenance

The approved two-conversation smoke used exactly two provider attempts and completed healthy booking and safety-escalation inference. Its original script retained summaries only; detailed historical side-effect evidence cannot be reconstructed and is not claimed.

Pickup/drop instruction A/B testing on 13 independently authored examples and four permitted DEV cases improved exact intent matches from **12/17 to 17/17**, pickup F1 from **0.6667 to 1.0000**, with strict field accuracy unchanged at **39/44** on those four DEV cases. This is targeted development evidence, not holdout accuracy.

An intermediate RC3 run exposed excessive semantic review and blocked legitimate bookings. It was stopped deliberately after 12 official responses, without publishing partial results. Its artifacts remain under `verification/final-evaluation/`. RC4 adds generalized language authorization corrections and a precise extraction-uncertainty instruction. Independent review-flag probes improved **2/6 to 6/6** while retaining genuine ambiguity. No individual holdout failures were inspected for tuning.

RC4 healthy DEV completed: intent macro-F1 **0.9828**, scorer field accuracy **0.9366**, strict field accuracy **0.9773**, booking accuracy **1.0000**, schema validity **1.0000**, escalation and lead precision/recall **1.0000**. There were five review flags, zero degraded requests, zero duplicates, zero missing tickets and zero forbidden-action violations. DEV used 38 actual provider attempts, including two failed/retried attempts; one thread has unavailable failed-attempt token usage. Mean reported calls were 1.0556, mean known tokens 1407.03, latency p50/p95 10,257/26,677 ms. This is development evidence only.

The current run is under `verification/final-evaluation-rc4/`, with a saved evaluated manifest. It runs 36 permitted DEV threads first and proceeds to the unchanged official 60-thread evaluator only after the quality/safety gate passes. The full set was previously evaluated, so this is explicitly a **repeat evaluation**, not an independent holdout. The actual mock server uses 15% failures, 1–3-second delays and seed 42.

Remaining provider project allowance is unknown. The shared verification attempt ledger is retained, with **104 attempts consumed before RC4** and a **240-attempt total ceiling**, not a fresh allowance. No key rotation or quota reset is used. Any failed provider attempt without returned usage leaves token consumption unknown.

Final metrics will be published only from the genuine scorer with actual tool checking enabled and duplicate tickets measured. The runner preserves scorer stdout exactly and records supplementary strict correctness, legitimate booking coverage, unauthorized reservations and Flight Recorder evidence separately. No scorer fields are manually repaired.

Reproduction commands and public configuration are in `RUNBOOK.md`; the thirteen-fix reconciliation is in `RELEASE_RECONCILIATION.md`; implemented security boundaries and remaining hosting limitations are in `RELEASE_SECURITY_AUDIT.md`.

Publication update: the user subsequently authorized one atomic submission commit and push. This does not authorize deployment; public HTTPS hosting remains untested.

## Final healthy official repeat ? measured results

All 60 requests completed with HTTP 200 and nonzero provider calls. Actual mock-tool checking was enabled, and duplicate tickets were measured. This is a repeat of a previously evaluated dataset, not an independent holdout. No individual failures were inspected for tuning after this run.

| Metric | Actual result |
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
| Actual official provider HTTP attempts | 65 |
| Actual DEV + official attempts | 103 |
| Retained shared verification attempts | 207 |
| Retained official Flight Recorder snapshots | 7/60 |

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

## Accounting correction and release limits

The unchanged scorer output is authoritative for its fields. `official/supplementary.json` correctly computes per-class/strict/reservation aggregates from all outputs and actual tool state, but its trace-derived usage fields aggregate only seven retained cockpit snapshots. Those usage fields are incomplete and must not be cited as full-run totals. `official/accounting-reconciliation.json` explicitly records this defect and the independently measured **65 official HTTP attempts** from the persistent ledger. The total equals the outputs' summed reported calls, but the successful/failed/retry/verification split cannot be independently established for all 60 threads. Failed-attempt token usage is unknown where no provider metadata or trace survived. Output token averages report known usage only; reasoning-token breakdowns are unavailable.

The final ledger is 207 retained attempts: 104 before RC4, 38 DEV and 65 official. It was not reset. At the observed official mean, 200 threads project to about 217 attempts before extra headroom. Provider/grader project allowance remains unknown; no free-tier capacity guarantee is made. No further live calls were made after this evaluation.

Actual mock tool state contains 60 tickets, 17 reservations and no duplicates. **17/21 eligible bookings executed; four legitimate bookings did not execute.** Zero unauthorized reservations does not establish full booking coverage. Fifteen responses required review. True abstention precision/recall cannot be derived from `acceptable_abstain` permission labels; the permission-based proxy is not a required-review gold standard.

Pickup/drop improved from historical F1 zero to **0.8889** (precision 0.8, recall 1.0, support 4). The historical source predates the authorization/security changes and is not a controlled baseline for attributing other metric changes. Final booking accuracy is 0.9167 versus historical 0.9667, and scorer field accuracy is 0.8539 versus historical 0.9732. These regressions and the 80.95% execution coverage are disclosed rather than hidden by abstention. Further changes need development evidence and a newly identified evaluation run; no dataset answers were hardcoded.

The missing 53 Flight Recorder snapshots are an unresolved persistence/evidence defect. `/process` suppresses optional snapshot-persistence exceptions, and the runner did not require 60 retained traces before publication. The exact runtime cause was not captured. Offline and isolated container persistence tests passed, which does not explain away this live failure. Existing genuine traces are preserved; missing traces were not fabricated or reconstructed as historical evidence.

Submission files, sanitized AI logs, screenshots, public configuration and startup/reproduction instructions exist, but the release is **not approved as complete**: full trace evidence and complete attempt-breakdown accounting remain missing. A literal fresh Git clone now passes exact fingerprint verification and both Docker image builds; the receipt is in `verification/submission-clean-clone.json`. Public HTTPS deployment remains untested. The later user instruction authorizes one atomic commit and push, preserving the disclosed release blocker; no deployment was performed.

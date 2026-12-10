> Subsequent release update: the healthy RC5 official repeat is now complete. Root results.json measures RC5; references below to RC4 root results or awaiting final evaluation describe the earlier audit phase. See [current final metrics](FINAL_EVALUATION.md) and [verification](RELEASE_VERIFICATION.md).

> Historical RC4 evidence. These official metrics do not measure RC5. Current implementation and verification: [RC5 audit](INDEPENDENT_AUDIT_REMEDIATION.md) and [release verification](RELEASE_VERIFICATION.md). The historical missing traces remain missing; current trace collection is separately verified.

# Final source and audit reconciliation

## Chronology and provenance

The M4 evaluation report identifies source fingerprint `d920a25be69d0bb960ed0a2e684b43bd429ace0ebe2eeac53c3cafc6e9e0ec37` and prompt `direct_v4_compact:c1e4cae169db`. Its saved 36-thread tuning run is timestamped 2026-12-09 19:39 UTC. RC2 was frozen after the independent remediation at 20:19 UTC with fingerprint `aa555e0406d484ec3219777299065bab9c5f0478d1823b0a150ebce333e43b90`. These are different implementations: the old M4 metrics do not measure positive authorization, advisor authentication or the persistent HTTP-attempt budget added afterward.

At this final reconciliation, RC2's fingerprint did not match the shared working tree. The differences were V5 prompt support, a Unicode highlight correction and new unvalidated evaluation/log/Lab scripts. No original audit mitigation was assumed fixed merely because a similarly named M4 component existed. The current source was inspected, the new scripts corrected and tested, and V5 retained only after the independent comparison below. The RC2 manifest is preserved in `verification/rc2-manifest.json`.

The complete final candidate is **revora-release-rc4**, fingerprint **e682a7d43ada298a39cc158fbda0caa8cb11ac4f720aff853f93e041e0ce6d78**, covering 118 source/build/configuration inputs. It includes application/frontend source, both Dockerfiles, Compose overlays, dependency manifests/lockfile, official evaluator source, mock source/data, evaluation scripts and split configuration. Secrets, generated outputs, active logs and the release manifest itself are excluded. Its evaluated manifest copy is retained with the final run. No individual holdout failures were read for optimization.

## Original thirteen findings — current verification

All original defects remain addressed; the intentionally failing pre-remediation receipts are preserved in `verification/audit-before.txt` and `verification/browser-before.txt`. Current tests use incorrect semantic proposals and actual mock-server state. The final offline run passes **189 tests**, including existing browser workflows and the independent adversarial tests.

| # | Current source location | Original defect reproducible now? | Existing mitigation and current regression evidence | Observed result / status |
|---|---|---|---|---|
| 1 | `agent/pipeline/authorization.py:authorize_booking`; `action_guard.py:_process_locked` | No in the tested cases | Positive date/window authorization, active corrections, accepted dealer offers; `test_positive_booking_authorization`, Reliability Lab unsafe/valid cases | Zero reservations in five unsafe Lab cases; five actual reservations in five legitimate cases. **FIXED** |
| 2 | `action_guard.py` reservation reconciliation; `agent/cockpit.py:CockpitBookingView`; `ActionWorkspace.tsx` confirmation | No | `test_changed_replay_preserves_reservation_and_requests_review`, replay/capacity matrix, concurrent changed-payload test and Lab replay | Old acknowledged slot retained; requested change unresolved with review; no new ticket or extra capacity. **FIXED** |
| 3 | `action_guard.py` semantic review initialization; `llm/extractor.py` verification | No | `test_semantic_abstention_creates_no_slot_ticket`; independent temporal resolution test; Lab abstention | Explicit review blocks reservation while creating a safe no-slot ticket. **FIXED** |
| 4 | `docker-compose.yml`, `docker-compose.public.yml`, `config.py:validate_deployment` | No | Actual evaluation/public containers; `test_public_mode_fails_closed`; cap changed inside recreated container | Public anonymous `/process` 403; required settings forwarded and startup fail-closed. **FIXED** |
| 5 | `llm/budget.py:provider_post`, all provider POST sites | No | Cap-one concurrent HTTP integration, retry/fallback/error tests, persistent-ledger/reviewer reserve tests, Docker recreation | Exactly one outbound attempt with cap one and two callers; restarts do not restore allowance. **FIXED** |
| 6 | `security.py:advisor_authorized`; cockpit session/store routes | No | `test_process_is_visible_only_to_advisor`, cookie/session-isolation tests, actual Docker ingestion/detail/note retrieval | Authorized advisors see and mutate live records; visitors cannot. **FIXED** |
| 7 | `CockpitPage.tsx` sequencing/identity checks; keyed `ActionWorkspace.tsx` | No | Delayed search/handover and note-draft browser tests | Old responses cannot switch the selected customer; drafts do not leak. **FIXED** |
| 8 | `CockpitPage.tsx:handleResetDemo` | No | `test_reset_refreshes_same_selected_record` and cross-visitor reset tests | Cleared notes/workflow do not remain in the selected sample. **FIXED** |
| 9 | `ActionWorkspace.tsx:handleFetchSlots` | No | Empty/503 refresh browser tests | Previous alternative disappears from the copyable draft. **FIXED** |
| 10 | `schema_validator.py`; availability/simulator date validation | No | Invalid/timezone/extreme/leap/out-of-service-range tests | Invalid input 422; legitimate out-of-calendar dates remain ordinary business outcomes. **FIXED** |
| 11 | `main.py` ingress/body/persistence budget; pipeline context/timeout; coordinator | No | Concurrent lock-wait/cancellation test, optional-persistence deadline test and existing reserve tests | Same deadline includes queueing and persistence; uncertain commit is not fabricated as acknowledged. **FIXED** |
| 12 | `cockpit_store.py:_connection`, thread-offloaded operations | No | Explicit-closure and exception/deletion tests; repeated API/browser store operations | Connections close on success/error; Windows temporary DB deletion succeeds. **FIXED** |
| 13 | Named data volume, historical `booking_outcome`, confirmation guard | No | Actual agent recreation/mock restart receipts in `verification/containers.json` | Cockpit/budget persist; mock reservations do not; stored snapshots require revalidation. **FIXED** |

The scope is the supplied mock contract and documented single-host persistent-storage topology. No finite test suite proves every natural-language construction. Unknown authorization patterns abstain; actual automation coverage must be read alongside the final strict metrics, not inferred from safety flags or abstention-adjusted scoring.

## Reliability Lab receipts

`python -m scripts.run_reliability_lab` passes **15/15** scenarios. The Lab script originally iterated the mock server's slot dictionary as if it were a list; that was corrected before using its results. Its pass criteria now check server ticket rows and total occupied-capacity deltas, not only returned booking status.

- Unsafe guard scenarios: **0 actual reservations / 5 cases** (invented date, invented window, unaccepted offer, withdrawal, unresolved semantic review).
- Legitimate coverage: **5 actual reservations / 5 eligible cases** (English, Hindi, Hinglish, split request, genuine request mixed with unrelated injection).
- Additional receipts: changed replay, identical concurrent retries, full slot conflict, unknown commit and forced post-commit response failure/recovery. The forced recovery retains one logical key, one server ticket and one capacity increment.

These are scenario-set denominators, not a universal 100% safety or language-coverage claim. See `verification/reliability_lab_results.json` and `tests/test_reliability_lab.py`.

## Pickup/drop correction

V4 listed pickup/drop without distinguishing the requested logistics action from the reason for servicing. V5 clarifies active dealership-driver logistics, self-delivery, fees, dealer-only offers, withdrawal/history and safety escalation independently of intent. It changes the intent instructions, not booking execution policy or the selected model.

| Comparison | V4 | V5 |
|---|---:|---:|
| Cases (13 synthetic + 4 permitted DEV_TUNE) | 17 | 17 |
| Exact intent matches | 12/17 | 17/17 |
| Pickup true positives / false positives / false negatives | 5 / 2 / 3 | 8 / 0 / 0 |
| Pickup F1 | 0.6667 | 1.0000 |
| Strict field accuracy on the four permitted development cases | 39/44 | 39/44 |
| Actual provider attempts, including overhead | 20 | 18 |

This small targeted comparison supports retention but is not an independent holdout result. Raw comparison receipts and exact prompt hashes are in `verification/pickup-comparison.json`. The comparison used `direct_v5_compact:7c71723f5a64`. RC4 retains those logistics instructions and selects `direct_v6_compact:ff383b3c4c0d`, verified in both the host and pinned Docker runtime. V6 additionally clarifies semantic uncertainty as described below.

## DEV quality gate and final correction

The intermediate RC3 live DEV run had intent macro-F1 0.9828 but field accuracy 0.5503 and booking accuracy 0.8056. Strict field accuracy without abstention credit was 0.9419. There were 25 review flags, including 21 semantic flags: the model confused ordinary advisor workflow with uncertainty about extracted meaning. The official evaluator was deliberately stopped after 12 saved responses; that partial run is preserved under `verification/final-evaluation/`. No partial scorer result replaced root `results.json`.

Using permitted DEV examples and independently authored language cases, RC4 corrects positive authorization for polite requests, explicit calendar dates, same-sentence replacements, old-appointment references, Hindi token boundaries and pickup wording. Twelve regression cases check actual mock-server side effects. V6 defines `needs_human` as extraction uncertainty; code continues to preserve genuine model abstention. A separate six-case live review-semantics probe improved from 2/6 correct flags with V5 to 6/6 with V6, including retained uncertainty on an ambiguous request. This measures review flags, not six perfect intent predictions. No individual holdout failures were inspected for these changes. The source-only fresh build, actual Docker checks and 189-test suite pass for RC4.

## Artifact discrepancies resolved explicitly

Both the historical root `results.json` and historical `official_60_scorer.json` have `tools_checked=false` and `duplicate_tickets=null`. The prior prose's claimed measured zero duplicates therefore lacks a matching persisted tool-verified scorer artifact. Those files are historical; they must not be repaired manually. The final runner uses the unchanged evaluator/scorer with `--tools`, saves actual server state, and copies genuine scorer stdout to root only after a complete healthy run.

The historical unlabelled files contain five escalations (`D063,D064,D069,D074,D076`), five leads (`D067,D073,D075,D088,D099`), and three injections (`D086,D094,D100`). The prior prose lists were incomplete. The outputs and summary remain unchanged, and this reconciliation is not new accuracy measurement of RC4.

The prepared two-attempt smoke test passed healthy Gemini inference (one call for booking, one for safety escalation) on the then-prepared audit image (the original image fingerprint was not retained). Its original script discarded detailed tool/trace receipts on cleanup, so that summary is not presented as a complete historical side-effect proof. The script now preserves receipts on future approved runs. The final RC4 evaluation is configured to retain full side-effect and Flight Recorder evidence; no extra smoke calls were made to reconstruct missing history.

## Final gate

The final live run is recorded separately in `FINAL_EVALUATION.md` and `verification/final-evaluation-rc4/`. It must report strict correctness, legitimate booking execution, unsafe reservations and review rate alongside the original scorer. True abstention precision/recall are not identifiable from `acceptable_abstain` permission labels; any proxy must be named as such.

Remaining provider quota is not programmatically readable from this API key. The verification window has a shared 240-attempt ceiling (104 attempts were already retained before the RC4 run; the ledger was not reset), stops before publishing a degraded result, and does not rotate keys to evade project limits. A model/grader project allowance is not inferred from Revora's configured public cap. No deployment, commit or push is performed.

## Final measured disposition

The healthy RC4 official repeat completed: macro-F1 0.9609, pickup F1 0.8889, strict field accuracy 0.9682, booking accuracy 0.9167; 17/21 legitimate bookings executed and zero unauthorized reservations. Actual tool scoring measured zero duplicate/missing tickets. Root results are genuine scorer bytes. **Release remains blocked by missing Flight Recorder evidence: only 7/60 snapshots survived.** The ledger measures 65 official provider attempts; the generated supplementary trace totals cover only seven and require the explicit accounting reconciliation. See `FINAL_EVALUATION.md` for full results, regressions and evidence limits. No further behavior changes or live calls followed this repeat.

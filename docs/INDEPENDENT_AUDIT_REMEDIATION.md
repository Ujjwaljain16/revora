> Subsequent release update: the healthy RC5 official repeat is now complete. Root results.json measures RC5; references below to RC4 root results or awaiting final evaluation describe the earlier audit phase. See [current final metrics](FINAL_EVALUATION.md) and [verification](RELEASE_VERIFICATION.md).

# Independent adversarial audit — RC5

## A. Executive summary

**READY FOR FINAL EVALUATION.** The original 13 controls were rechecked and additional defects corrected across authorization, tools, evidence, persistence, accounting, security and browser state. The candidate passes 269 tests, seven targeted behavioral mutations, 15 Reliability Lab scenarios, actual Docker tool/state checks, two healthy Gemini smoke calls, and a fresh source-only build. This audit session performed no official evaluation, locked holdout, replacement results.json, commit, push or deployment. Another session committed and pushed four changes during verification; see section M.

The most consequential new finding was mismatched availability: the response could abstain after a wrong-date reservation already existed on the mock server. Validation now precedes reservation. Corrections also ground model identity hints, preserve unresolved commit payloads, and eliminate cross-OS SQLite access that lost cockpit snapshots. Prevention was checked alongside legitimate booking coverage; abstention alone was never proof of safety.

The [finding register](audit/findings.json) contains severity, files/invariants, reproduction, expected/observed behavior, cause, correction, tests, evidence and limitations for 13 original controls, 20 additional fixed finding groups and one open deployment limitation. Before-fix and failed-attempt logs are preserved. The previous report is archived under docs/history; RC4 official metrics remain historical.

## B. Original 13 findings

All are fixed within the stated mock-tool/language boundaries; none is waived.

| ID | Finding | Verification |
|---|---|---|
| A01 | Positive booking authorization | Lab: 5/5 legitimate, 0/5 unsafe reservations |
| A02 | Changed-request replay | Acknowledged reservation preserved; no replacement ticket |
| A03 | Semantic abstention | No reservation despite incorrect model proposal; mutation detected |
| A04 | Public configuration exposure | Public authentication and secret/config regressions |
| A05 | Atomic public attempt cap | Concurrent caps; budget survives agent recreation |
| A06 | Advisor record ownership | Visitor/advisor isolation; ownership mutation |
| A07 | Frontend thread identity | Replay retains original logical thread identity |
| A08 | Reset isolation | Transactional generations reject stale writes |
| A09 | Stale availability | Recheck; pre-reservation date/window validation |
| A10 | Date handling | Timestamp ordering, relative dates, corrections and deadlines |
| A11 | Request deadlines | Admission, locks, recovery and persistence included |
| A12 | SQLite lifecycle | Initialization/error paths close connections |
| A13 | Execution visibility | HTTP collection; 64/64 traces survive recreation |

Historical reproductions remain in docs/verification/audit-before.txt and browser-before.txt. The register maps each to a current regression rather than relying on historical test counts.

## C. Newly discovered findings

P0 groups: fabricated identity becoming lookup authority, wrong-date availability committing before validation, conflicting retries after uncertain commits. P1 groups: cross-OS WAL access, sales context/negation, reset races, deadline recovery losing danger/usage, chronology, fabricated evidence/duplicate message IDs, public body/retention limits, Unicode credentials, dependency exposure, simulator close races, malformed provider envelopes, truncated identity search, missed direct safety signals, reasoning-token/attempt accounting, pre-network ledger admission. The P2 product fix removes an unsupported “Zero-Missed” claim, adds a visible live-form privacy/shared-capacity notice, and corrects the character-limit label.

These were confirmed by targeted failures, actual server state or inspected browser output. Dependency advisories are exposure, not a demonstrated exploit. Language tests prove finite cases. Each root cause and before/after artifact is in the register.

## D. Invariant verification

[RELIABILITY_INVARIANTS.md](RELIABILITY_INVARIANTS.md) maps 18 invariants to enforcement, executed tests, side effects and boundaries. The request was traced from HTTP through identity/semantics to guards, durable pending operations, tools, receipts and advisor views. Model output never supplies its own booking authority. Unknown commits remain unknown; changed unresolved payloads stop rather than replaying an old reservation after withdrawal.

## E. Reliability Lab

Deliberately incorrect model proposals are checked against actual mock-server tickets and capacity. The Lab passed **15/15 scenarios**, with **5/5 legitimate bookings** and **zero reservations in five unsafe cases**. Full-slot fallback, post-commit uncertainty, concurrent replay and acknowledged-slot preservation are covered. See [results](audit/reliability-lab-release.json).

Seeded properties add 18 legitimate and 18 unsafe multilingual authorization cases, all correct. Sixteen concurrent requests for eight logical threads yield eight tickets with bounded capacity. Forty-eight concurrent admission attempts across caps 1/2/5 match observed HTTP counts. Retention cases protect live/shared records. These are seeded checks, not exhaustive Hypothesis exploration.

## F. AI engineering quality

The compact V6 prompt/schema remain unchanged. Corrections strengthen deterministic reconciliation and transport/accounting rather than adding another model pipeline. Sales evidence respects customer intent, negation, context and Unicode boundaries in English, Hindi and Hinglish. An initially over-restrictive guard reduced DEV lead recall and was corrected with generalized examples, without inspecting individual holdout failures.

The permitted 36-thread **offline proposal replay** gives macro-F1 0.982823, scorer field accuracy 0.936616, strict field accuracy 0.977273, booking accuracy 1.0, legitimate coverage 13/13, zero unauthorized/duplicate/missing tickets, schema validity 36/36, escalation and sales precision/recall 1.0. Cached proposals incur zero new inference: these are reconciliation results, not fresh model accuracy. The previous generalized pickup/drop correction already exists in the evaluated parent; historical pickup/drop F1 is 0.8889. No dataset-specific pickup/drop rule was added.

Two actual Gemini smoke attempts succeeded, with grounded booking, safety escalation, two tickets, one reservation and valid schemas. Known usage totals 2,512 tokens. Flight Recorder evidence exists for both. Failed-attempt tokens remain unknown when provider metadata is absent. Gemini reasoning tokens are included once, consistent with [Google usage metadata](https://googleapis.github.io/js-genai/release_docs/interfaces/types.UsageMetadata.html); compatible OpenAI completion totals are not double-counted.

## G. Security

[RELEASE_SECURITY_AUDIT.md](RELEASE_SECURITY_AUDIT.md) covers credentials, signed strict cookies, public limits, ownership, admission, native storage, advisor-only evidence access, rendering, dependencies and hosting. Declared runtime and npm audits report zero known advisories after updating FastAPI/Starlette. Artifact scanning checks configured secrets without exposing them. No universal security or compliance certification is claimed.

## H. Product quality

Playwright verifies saved/live landing workflows, zero saved-demo inference, Evidence Lens highlights, advisor records, simulator identity, close/reset races and desktop/mobile layouts. Screenshots in docs/screenshots were refreshed by actual browser workflows. Confirmations distinguish available/requested slots from committed reservations; recovery slots are not labelled reserved. Live records remain advisor-accessible. The landing form warns against real personal/financial data and discloses shared capacity; an absolute handover claim was removed after screenshot review.

## I. Performance

The 64-request Docker run measured p50 **450.48 ms**, p95 **584.44 ms** with a local controlled-provider fixture, actual HTTP tools, and tool delay/failure disabled. These are **offline integration timings**, not Gemini latency. One injected retry yields 65 provider POSTs = 65 trace events = 65 persistent ledger entries. All 64 tickets/snapshots survive agent recreation; one authorized reservation and zero unauthorized/duplicate tickets were observed. Historical Gemini latency is reported separately. No current 200-thread live or saturation claim is made.

## J. Testing

The final pinned suite is **269 passed, two dependency deprecation warnings**, including original mock tests and browsers. TypeScript/Vite build passed. Seven selected mutations caused behavioral failures; restored focused tests passed. Docker evaluation/public checks cover auth, configuration recreation, records/notes, cap persistence and mock-state loss. No-cache source-only build passed without .env/node_modules. Commands and outputs: [RELEASE_VERIFICATION.md](RELEASE_VERIFICATION.md).

## K. Before and after

| Before | Corrected behavior |
|---|---|
| Wrong-date tool response could reserve then abstain | Validate before reservation; assert actual tool state |
| Model hints could influence identity authority | Customer-text grounding; uncertainty for truncated searches |
| Unknown changed payload could produce a different commit | Durable original payload; changed unresolved request does not POST |
| Cross-OS reader caused 39/40 failed snapshot writes | HTTP collection; 64/64 snapshots after recreation |
| Recovery could lose danger or usage | Preserve known safety/usage; unknown tokens stay unknown |
| Closed simulator could publish stale results | Pending/generation guards and browser regression |
| Incomplete traces could publish misleading aggregates | Completeness gate |
| Marketing implied absolute safety | Bounded claim and privacy notice |

This compares the audited RC4-derived intake and corrected RC5. Historical RC2 remains an archived intermediate candidate.

## L. Remaining limitations

The contract lacks cancellation/transactional rescheduling and real ownership authentication. Permanent outages cannot guarantee ticket completion; unknown commits need reconciliation. Mock restart erases authoritative reservations/idempotency; disk loss erases history/budgets. UI retention does not manage append-only disk growth. Single-host/shared storage is the supported cap topology. Free ephemeral hosting cannot guarantee persistence; no free durable public arrangement was verified. Semantics remain finite/model-dependent. Provider/grader remaining quotas are unknown. No fresh official RC5 full-set metrics or production deployment behavior is claimed. Fifty-three historical RC4 traces remain missing.

## M. Release candidate

`revora-release-rc5-audit`; SHA-256 **b9b520f09ff09cd500dfb58188b1b57c08c9a595402a578dd7e1aee112343103**, 134 inputs; base Git 5c4066705184641dc828341ba768fe87d90207f3. Gemini gemini-3.5-flash-lite; direct_v6_compact:ff383b3c4c0d; A_conv_only; targeted verification enabled. FastAPI 0.165.2 / Starlette 1.6.0. Frontend/freezer-only changes after smoke are reconciled by backend hash parity; final suite/build use this final fingerprint.

## N. Final recommendation

**READY FOR FINAL EVALUATION.** Required engineering controls have executable evidence for authorized execution, unauthorized prevention, controlled-provider accounting, durable traces and healthy Gemini integration. This does not claim perfect production readiness or authorize deployment. A later authorized official repeat must use unchanged scoring, actual tools and complete receipts. Root results.json remains genuine historical RC4 scorer output.


## Shared-session reconciliation and Render boundary

The audit baseline was `5c4066705184641dc828341ba768fe87d90207f3`. During final verification another session created and pushed four commits, including a final sanitized-log filename rename, ending at `57c0e65c289751784df31507d46af4b615e020a4` (confirmed by read-only origin/main lookup). The user then confirmed that session fully stopped. These operations were not performed by this audit session and were not reverted. The final fingerprint now includes its Dockerfile.render, render.yaml and deploy/start_single.py, plus the freezer update that includes these deployment inputs. No backend/model/tool bytes changed after the healthy smoke.

The new free Render blueprint stores records, receipts and budgets in `/tmp/revora_data`, without a persistent mount. This profile cannot promise daily-cap/history survival across instance replacement. It is an ephemeral demonstration option, not the verified durable deployment. Local build/health/auth checks are recorded in [render-profile.json](audit/render-profile.json); no remote deployment or new inference was performed. Use the verified native-volume Compose profile for durable evaluation. This deployment limitation remains open and is not hidden by the final-evaluation recommendation.

The full suite was repeated against the final fingerprint after the last external log-export rename. Backend parity, a fresh source-only rebuild, Render-specific offline checks and final hash verification reconcile the current tree. The new launcher is covered by the separate offline build/health/auth check, not by a claim that all 269 Python tests exercise it.

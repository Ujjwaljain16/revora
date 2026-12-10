> Latest RC5 live attempt stopped during DEV_TUNE on provider quota exhaustion (28 successful calls, one HTTP 429). The official repeat did not start; root results remain historical RC4. See [attempt evidence](verification/final-evaluation-rc5-repeat/REPORT.md).

# RC5 release verification

**Status: READY FOR FINAL EVALUATION.** This is an audited working-tree candidate, not a new official benchmark or a published release. This audit session performed no commit, push, deployment, locked-holdout run or replacement root results.json. Another session committed/pushed application and hosting files while verification was running; its remote deployment was not independently verified.

Candidate: `revora-release-rc5-audit`. Source SHA-256: `b9b520f09ff09cd500dfb58188b1b57c08c9a595402a578dd7e1aee112343103` across 134 inputs. Base Git revision: `5c4066705184641dc828341ba768fe87d90207f3`. Configuration: Gemini `gemini-3.5-flash-lite`, `direct_v6_compact:ff383b3c4c0d`, `A_conv_only`, targeted verification enabled. Consult the [manifest](../experiments/release_candidate_manifest.json) for individual file hashes and dependency versions.

| Check | Actual result | Evidence |
|---|---|---|
| Complete Python suite, original mock tools and Playwright | 269 passed; two dependency deprecation warnings | [text](audit/frozen-tests.txt), [JUnit](audit/frozen-tests.xml) |
| Frontend production build | TypeScript and Vite passed | [build](audit/frontend-final.txt) |
| Reliability Lab | 15/15; 5/5 legitimate reservations, 0/5 unsafe reservations | [results](audit/reliability-lab-release.json) |
| Seeded properties | Seed 614271; 36 authorization cases, 16 concurrent requests/8 threads, 48 budget attempts, retention bounds | tests/test_audit_properties.py, full suite |
| Selected behavioral mutations | 7/7 killed; restored focused suite passed | [results](audit/mutations/results.json) |
| Actual Docker HTTP tools and controlled provider | 64 requests/tickets; zero duplicates; 1 authorized reservation; zero unauthorized; post-commit recovery passed | [results](audit/runtime-release/results.json) |
| Trace/accounting durability | 64/64 snapshots before and after agent recreation; 65 observed POSTs = 65 trace events = 65 persistent ledger attempts | same runtime artifact |
| Public/evaluation container configuration | Auth, no public mock port, records/notes, cap and configuration recreation passed | [results](audit/containers-release/containers.json) |
| Fresh source-only Docker build | No-cache build passed; no .env or local node_modules | [snapshot](audit/clean-frozen/clean-snapshot.json) |
| Genuine Gemini smoke | Exactly 2 healthy actual attempts, 2 schema-valid outputs/tickets, 1 grounded reservation, safety escalation, no duplicates | [results](audit/live-smoke/live-smoke.json) |
| Dependency audit | npm zero advisories; declared Python runtime tree zero known advisories after update | audit/npm-audit.json, audit/python-dependency-audit-after.json |

The smoke used synthetic conversations under explicit authorization and the tool approval mechanism. It consumed 1,975 known prompt tokens and 537 completion tokens (2,512 total). Both outputs had safe_mode=false and successful inference; degraded HTTP 200 was not accepted. This is two-conversation integration evidence, not an accuracy benchmark. Gemini remaining daily allowance was not discoverable. No key rotation or extra live attempts were used. Failed responses without provider metadata cannot yield exact token usage; unknown remains null.

The final edits after this smoke correct frontend claims/privacy copy, add browser assertions, reconcile freezer metadata, include externally added deployment inputs, and rename the sanitized Antigravity export. Backend/model/tool byte parity with the smoke-tested Docker image is checked in [source reconciliation](audit/source-reconciliation.json). Older runtime artifacts name the preceding full-source fingerprint; their backend hashes are identical. The final full suite and fresh build use the final fingerprint above. A literal clone cannot contain these uncommitted changes: fresh-snapshot reproducibility is verified, current-candidate Git-clone reproducibility awaits an authorized commit.

The 36-thread permitted DEV_TUNE proposal replay uses previously cached healthy proposals with zero new inference and actual in-process mock tools. It gives macro-F1 0.982823, scorer field accuracy 0.936616, strict field accuracy 387/396 = 0.977273, booking accuracy 1.0, legitimate coverage 13/13, zero unauthorized/duplicate/missing tickets, schema validity 36/36, escalation and sales precision/recall 1.0. These are **offline guard/reconciliation results**, not fresh healthy model metrics. An initial sales guard regression was detected and corrected using generalized multilingual examples; earlier runs remain preserved. See [replay](audit/dev-proposal-replay-release.json).

Root results.json remains the genuine historical RC4 repeat evaluation, not independent holdout evidence and not RC5 metrics. Its SHA-256 is `e557fd6d5bcc21b9469506b4efd60600b338124475fa8283da2b2206edbeb8ae`. Historical macro-F1 was 0.960914, scorer field accuracy 0.853939, strict field accuracy 0.968182, booking accuracy 0.916667, legitimate bookings 17/21, zero unauthorized/duplicate/missing tickets, 60/60 valid schemas, 65 actual provider attempts, and only 7/60 retained snapshots. The missing 53 historical traces are not recoverable. See [historical evaluation](FINAL_EVALUATION.md) for all class-level metrics and latency; no scorer result was edited.

## Reproduction

Run from the repository root. Install Python dependencies from agent/requirements.txt, requirements-dev.txt and mock-tools/requirements.txt into an isolated environment, and install Playwright Chromium. The audit used `data/audit-tools/.venv/Scripts/python.exe` with FastAPI 0.165.2, Starlette 1.6.0 and Pydantic 2.10.4. For Linux, use the corresponding venv Python path. Never put credentials in shell arguments or artifacts.

```sh
cd frontend
npm ci
npm run build
cd ..
python -m pytest tests mock-tools/tests -q
python -m scripts.freeze_release --verify
python -m scripts.run_reliability_lab --out docs/audit/reliability-lab-reproduction.json
python -m scripts.run_audit_mutations
python -m scripts.verify_audit_runtime --run-name runtime-reproduction
python -m scripts.verify_containers --out-dir docs/audit/containers-reproduction
python -m scripts.verify_clean_snapshot --out-dir docs/audit/clean-reproduction
python -m scripts.replay_dev_audit --out docs/audit/dev-replay-reproduction.json
```

Use fresh output names; preserve existing evidence. The controlled-provider runtime is offline with respect to Gemini, but uses actual HTTP mock tools. The runtime verifier creates and removes only its own Compose project and volumes. Docker checks need Docker Desktop with Linux containers. The evaluation profile binds localhost; the public profile additionally needs distinct process/advisor secrets, HTTPS and durable native Linux storage as described in the runbook.

Official evaluator commands remain documented in [RUNBOOK](RUNBOOK.md) and [historical evaluation](FINAL_EVALUATION.md). They were deliberately not run during this audit. Any later full-set evaluation must be labelled a repeat, use unchanged supplied scoring/tools, collect authenticated HTTP traces, enforce completeness, measure actual duplicate/missing tickets, and write genuine scorer output only. New live inference requires quota planning and applicable tool approval.


## Shared-session reconciliation and Render boundary

The audit baseline was `5c4066705184641dc828341ba768fe87d90207f3`. During final verification another session created and pushed four commits, including a final sanitized-log filename rename, ending at `57c0e65c289751784df31507d46af4b615e020a4` (confirmed by read-only origin/main lookup). The user then confirmed that session fully stopped. These operations were not performed by this audit session and were not reverted. The final fingerprint now includes its Dockerfile.render, render.yaml and deploy/start_single.py, plus the freezer update that includes these deployment inputs. No backend/model/tool bytes changed after the healthy smoke.

The new free Render blueprint stores records, receipts and budgets in `/tmp/revora_data`, without a persistent mount. This profile cannot promise daily-cap/history survival across instance replacement. It is an ephemeral demonstration option, not the verified durable deployment. Local build/health/auth checks are recorded in [render-profile.json](audit/render-profile.json); no remote deployment or new inference was performed. Use the verified native-volume Compose profile for durable evaluation. This deployment limitation remains open and is not hidden by the final-evaluation recommendation.

The full suite was repeated against the final fingerprint after the last external log-export rename. Backend parity, a fresh source-only rebuild, Render-specific offline checks and final hash verification reconcile the current tree. The new launcher is covered by the separate offline build/health/auth check, not by a claim that all 269 Python tests exercise it.

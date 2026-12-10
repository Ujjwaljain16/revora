# Release security and persistence audit

Applies to `revora-release-rc4`; the thirteen controls introduced in RC2 remain in place. Current regression evidence is 189 passing tests plus actual Docker receipts; see `RELEASE_RECONCILIATION.md`. This is a review of the implemented controls and executed regressions, not a penetration-test certification or a dependency-vulnerability scan.

## Deployment modes

Local grader/evaluation mode uses `docker compose up --build`. `/process` is available without advisor authentication or simulator quotas. Default host mappings bind to `127.0.0.1`, including the mock-tools testing port. The agent always points to `http://mock-tools:8081` inside Compose; the host's local tools URL is deliberately not forwarded.

Public mode uses:

```sh
docker compose -f docker-compose.yml -f docker-compose.public.yml up --build -d
```

Set distinct random `PROCESS_AUTH_TOKEN` and `ADVISOR_AUTH_TOKEN` values of at least 16 characters through the deployment environment. Do not put them into source files or frontend build variables. A reviewer token is optional and must also be kept server-side. The public overlay fixes deployment mode to `public_demo`, removes the mock-tools host port, and fails interpolation if required tokens are absent. Application startup independently validates credentials and limits. Put the agent behind an HTTPS reverse proxy; the public advisor cookie requires HTTPS.

Compose explicitly forwards security, simulator, persistence, deadline, provider, prompt and retry settings. `COCKPIT_DB_PATH` and `PUBLIC_BUDGET_DB_PATH` must reside under the mounted `/app/data` directory for the provided persistence guarantee. `.env` remains excluded by `.dockerignore` and is never copied into the image. The frontend bundles no credential. `/health` reveals only selected model/prompt/mode, configured numeric public cap, and whether advisor authentication is configured.

Actual isolated containers verified evaluation mode and public mode, anonymous public processing rejection, authorized ingestion, and cap changes via an interpolation env file. The real developer `.env` was not edited or printed. See [containers.json](verification/containers.json). The clean build's actual exit code is in [docker-build-summary.json](verification/docker-build-summary.json).

## Advisor authorization

`POST /api/cockpit/advisor/login` accepts the configured advisor credential and sets a signed eight-hour cookie. The cookie contains an expiry and random nonce with an HMAC signature; it does not contain the advisor secret. Attributes: HttpOnly, SameSite=Strict, Secure in public mode. `POST /api/cockpit/advisor/logout` deletes it. Advisors may alternatively authenticate with `X-Revora-Advisor-Token`, useful for server-side integrations and tests.

The cockpit sign-in form uses a password input and immediately clears its transient React state after login. It uses no localStorage or baked-in secret. Successful login reloads into the live workspace. Public visitor cookies cannot select protected sample/live session constants or grant advisor privileges. Reads and note/handover/sales mutations select the same authenticated scope. A guessed thread ID does not cross the visitor/live boundary. Public demo reset cannot clear the live workspace.

The mechanism provides one shared advisor role. It has no individual audit identity, account recovery, MFA or per-dealership authorization. Use long generated credentials, HTTPS and ordinary reverse-proxy access/rate controls for a hosted demo. This work does not add a full identity platform.

## Public inference budget

The ledger consumes an attempt immediately before each provider HTTP POST. Both Gemini POST sites and both OpenAI-compatible POST sites use this boundary; internal compatibility fallback requests therefore count too. Retries, JSON repair and targeted verification cannot bypass it. Consumption commits before network execution, and is never refunded after provider timeout, response parsing failure or an application exception. A cancelled reservation may conservatively consume budget without issuing a request; that cannot cause overspend.

The key is the UTC calendar date. Reset is at **00:00 UTC / 05:30 IST**, using the deployment host clock. All sessions and credentials in this deployment share the configured cap. Anonymous attempts stop at `cap - reviewer_reserve`; a valid reviewer token can consume the reserve but cannot exceed the total cap. A public-budget error is separate from a provider daily-quota error and does not poison the provider's quota breaker. Exhaustion enters Safe Mode; it does not fabricate a healthy inference.

Supported topology: a single deployment host with every agent worker using the same persistent SQLite ledger. `BEGIN IMMEDIATE` and a busy timeout enforce atomic increments across threads/processes sharing that file. Independent replica-local databases do not provide a global cap. UTC clock rollback, deleting/restoring an old ledger or discarding its persistent volume requires operator attention; do not use those operations to circumvent provider quotas. Revora's cap is an application limit, not a statement of the provider's actual project allowance.

The public middleware scopes every inference-consuming request, including authenticated direct `/process`; anonymous `/process` is rejected before processing. Local evaluation mode intentionally uses no public attempt restriction. Separate simulator RPM, per-session and concurrency controls remain bounded request-admission controls; their counters are process-local, so only the persistent provider-attempt ledger is claimed as a hard global quota.

The tests exercise cap one with simultaneous sessions, provider retries, compatibility fallback, unavailable verification budget, timeout, application exception, persisted restart and UTC-day reset. Actual Docker verification consumes two ledger attempts across agent recreation and rejects the third. Controlled providers produce no external network traffic.

## Persistence lifecycle

| Event | Cockpit / budget | Authoritative workshop state | Advisor behavior |
|---|---|---|---|
| Agent process restart | Persists on `/app/data` | Unchanged if mock-tools stays running | Stored reservations require revalidation; opaque replay metadata remains unverified if not independently known. |
| Agent container recreation | Persists through named volume | Unchanged if mock-tools stays running | Notes and live records remain accessible to authenticated advisors. |
| Mock-tools restart | Stored history remains | Tickets, slot occupancy and idempotency memory reset | Stored snapshots remain explicitly historical/unverifiable. No existing appointment is assumed current. |
| Rebuild/recreate entire deployment | Named volume remains unless explicitly removed | Recreated mock-tools loses memory | Revalidate workshop state; do not treat the DB as an authoritative booking database. |
| `docker compose down --volumes` | Deleted | Mock memory also lost when stopped | New empty deployment; prior quota history no longer available. This is not a normal daily reset mechanism. |
| Ephemeral hosting storage loss | Lost unless mounted external durable storage is provided | Supplied mock remains volatile | No persistence guarantee; do not present historical bookings as live. |

The supplied tool server has no ordinary ticket lookup/cancel/reschedule endpoint. Runtime code does not call its admin endpoints. No automatic revalidation or cancellation capability was invented. A stored reservation confirmation is suppressed until workshop revalidation. Test-only container scripts inspect the audit mock's admin state to prove the lifecycle behavior.

## Validation, deadlines and UI integrity

Input schemas are unchanged. A registered format checker enforces timezone-aware timestamps and supported years before temporal arithmetic. Invalid input returns 422, while a valid service date outside the fixture calendar produces an ordinary no-slot outcome.

The processing deadline begins at HTTP ingress and includes single-flight lock waiting. Tool/provider operations have total await bounds as well as HTTP phase timeouts. Cancellation releases locks. An interrupted in-flight commit may have reached the server and is explicitly represented as unknown; a timeout response cannot claim an acknowledged ticket or booking.

Browser regressions deliberately delay fetch completions. Queue/detail/workflow responses cannot select a different customer; keyed workspace state isolates note drafts and selected alternatives; reset invalidates prior UI callbacks. Availability refresh immediately discards the old alternative. Copyable confirmations use only actual confirmed metadata and are suppressed for historical/unverifiable reservations.

## Secrets and artifact integrity

`python -m scripts.check_release_integrity` scans source, tests, scripts, documentation and non-holdout experiment artifacts for known key/private-key patterns and copies of configured credential values. It prints paths/counts only, never secret values. It excludes the expected local `.env`, dependencies, generated UI assets and holdout material. It also checks `git diff HEAD` for the protected starter-kit paths. Exact output is in [integrity-and-secrets.json](verification/integrity-and-secrets.json).

No known secret matches were found in the scanned content. This is a targeted secret scan, not proof that every possible secret encoding is absent. No dependency CVE assessment was claimed.

The working tree was not committed or pushed. Historical tuning artifacts were retained and not relabeled as corrected-release accuracy. The prior manifest is preserved in [release-manifest-before.json](verification/release-manifest-before.json); the updated manifest records per-file hashes and the corrected candidate fingerprint.

## Remaining release gate

The initial smoke-test approval rejection was subsequently resolved by explicit user authorization and tool approval. The two-attempt synthetic Gemini smoke completed healthy booking and safety-escalation inference. Its original script retained summary evidence only; detailed historical side effects cannot be reconstructed. Current live evaluation status and retained receipts are recorded in `FINAL_EVALUATION.md`. Offline tests alone do not establish provider quota or live inference health. Public HTTPS hosting has not been exercised because deployment is not authorized. No commit or push was performed.

## Final live evidence exception

RC4 completed the healthy official repeat, but only 7/60 cockpit/Flight Recorder snapshots were retained. The other 53 are missing, despite complete scorer outputs and actual mock tickets. Snapshot persistence exceptions are suppressed by `/process`; the exact runtime cause was not retained. Isolated container persistence checks do not establish completeness under the final evaluation workload. The release remains blocked by this evidence defect; see `FINAL_EVALUATION.md` and `verification/final-evaluation-rc4/official/accounting-reconciliation.json`. No missing traces were fabricated.

## Authorized submission publication

The user subsequently authorized one atomic commit and push to `Ujjwaljain16/revora`, without a co-author trailer. The current README replaces the starter overview at that request. Schemas, datasets, evaluator, mock tools and the assignment remain unchanged from the pre-submission base. A literal fresh Git clone passes the evaluated fingerprint and builds both Docker images. This publication does not resolve the missing Flight Recorder evidence or authorize deployment.

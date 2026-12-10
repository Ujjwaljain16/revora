# RC5 release security audit

Audit date: 10 December 2026. Scope: source, dependencies, process/advisor/public boundaries, local Docker profiles, frontend rendering and submission artifacts. This is engineering verification, not a penetration-test certification or production compliance claim. The previous report is preserved under docs/history.

## Trust boundaries

Public mode requires distinct process/advisor credentials and durable storage; memory-only public storage is rejected. `/process` requires process authorization. Advisor record, receipt, attempt-ledger and mutation endpoints require advisor authorization. Visitor simulations cannot list or mutate another visitor's records. Config responses expose safe effective settings, never secrets. Credential comparison uses constant-time UTF-8 comparison and fails closed for invalid Unicode.

Advisor sessions are signed, expire after eight hours, and use HttpOnly, SameSite=Strict cookies with Secure in public mode. Public visitor cookies also use Secure. CSRF defenses rely on strict same-site cookies, JSON mutation requests, isolated credentials and no permissive credentialed CORS. Deploy behind HTTPS on a trusted origin; malicious same-origin scripts and a compromised host are outside this boundary. React renders customer/evidence text as text, not injected HTML. SQL values use parameters, with visitor ownership checked before mutation.

Public bodies are bounded to 64 KiB before JSON parsing. Public workspace writes have a shared 60/minute limit and simulation throttles. Every provider HTTP attempt consumes atomic persistent UTC-day budget before networking, including retries/fallbacks. Public pre-network ledger failure blocks inference; consumed allowance is not refunded. The reviewer reserve is inside the configured total, not extra provider quota. Invalid public settings fail startup. Multi-host independent ledgers are unsupported.

## Persistence and privacy

Use a native Linux Docker volume for `/app/data`. Do not open live Linux SQLite/WAL from Windows: the audit reproduced 39/40 failed snapshot writes with a host reader, then verified 64/64 snapshots and restart recovery using authenticated HTTP collection. Initialization failures close connections and updates use bounded retries. Known acknowledged tool actions survive noncritical cockpit storage errors and receive redacted diagnostics/correlation identifiers.

Visitor UI retention is write-triggered: seven-day expiry, 1,000 global visitor records, 5,000 visitor events/reset-generation entries, and the latest 100 notes per visitor record. Live/shared records and pending commits are protected from visitor pruning. **Append-only receipts and attempt-ledger history are not erased by UI retention.** Operators must define retention, backups, disk monitoring and deletion for these stores. They may contain synthetic conversation excerpts and are advisor-restricted. Both persistence mechanisms share a host failure domain and cannot survive permanent volume loss. No personal-data compliance claim is made.

Landing and simulator forms warn users to enter mock details only and disclose shared workshop capacity. Closing/resetting a UI does not undo acknowledged actions. Public capacity consumption remains a deliberate shared demo behavior, with finite controls rather than per-visitor inventory.

## Dependencies and artifacts

The pinned runtime moved from FastAPI 0.115.6 / Starlette 0.41.3 to FastAPI 0.165.2 / Starlette 1.6.0. The initial audit found seven unique Starlette advisory IDs; graph duplication produced more records. Some affected paths are unused, so advisory presence is not evidence of successful exploitation. The declared runtime dependency audit after updating reports zero known advisories; npm audit also reports zero. This excludes unknown vulnerabilities, OS packages and an exhaustive container-image assessment. Primary references: [Starlette advisories](https://github.com/Kludex/starlette/security/advisories), [FastAPI release notes](https://fastapi.tiangolo.com/release-notes/). Evidence: audit/python-dependency-audit*.json and audit/npm-audit.json.

`.env`, data/, generated receipts, databases and dependency directories are excluded from submission/build contexts. `.dockerignore` excludes audit/history logs. Genuine ai-logs exports redact credentials and omit hidden reasoning/internal instructions. The final scan compares configured secret values without printing them, checks common credential signatures, and verifies protected starter files and historical results: [integrity.json](audit/integrity.json). This is a current-artifact scan, not an exhaustive historical Git-object scan.

## Hosting

This audit session deployed no service and created no billing resource; a parallel-session log claims a deployment, which this audit has not independently verified. The local persistent-volume profile is verified. Public HTTPS and durable storage remain operator tasks.

Render free services have ephemeral filesystems and cannot attach persistent disks; persistent disks require a paid instance. Free Render therefore cannot promise persistent daily-budget/history state after replacement. See [free services](https://render.com/docs/free) and [persistent disks](https://render.com/docs/disks).

Current Hugging Face documentation distinguishes free static hosting from creating compute-backed Gradio/Docker Spaces, which requires a paid plan; default compute disk is ephemeral. The former blanket recommendation of free durable Docker Space hosting is unsupported. See [Spaces overview](https://huggingface.co/docs/hub/spaces-overview) and [Space management](https://huggingface.co/docs/huggingface_hub/guides/manage-spaces). No genuinely free full persistent public arrangement was verified.

## Residual exposure

Mock tools retain authority in memory. After restart, stored reservations are historical and require revalidation. Outages, unresolved commits, incomplete identity and ambiguous language require human intervention. Record association is not ownership authentication. Shared-capacity abuse is bounded, not eliminated. Remaining provider quota is unknown. Deliberate deletion/permanent loss of the ledger destroys accounting state. These are operational limits, not concealed guarantees.


**New hosting profile:** render.yaml added by another session selects free hosting and `/tmp/revora_data`. Its durability gate is not satisfied. Local container checks are in [render-profile.json](audit/render-profile.json). This profile is not evidence of durable public budget enforcement; the recommendation to evaluate RC5 applies to the verified persistent Compose profile.

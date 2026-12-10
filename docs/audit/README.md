# Independent audit evidence

Start with [the A–N report](../INDEPENDENT_AUDIT_REMEDIATION.md), [verification commands](../RELEASE_VERIFICATION.md), [invariants](../RELIABILITY_INVARIANTS.md), and [security boundaries](../RELEASE_SECURITY_AUDIT.md).

Current evidence:

- findings.json: 13 original controls fixed, 20 additional groups fixed, one open ephemeral-hosting durability limitation.
- frozen-tests.txt/xml: final 269-test suite and two deprecation warnings.
- frontend-final.txt and ../screenshots/: actual build and browser screenshots.
- reliability-lab-release.json: actual mock-server reservations/tickets; both legitimate coverage and unauthorized prevention.
- mutations/results.json: seven selected behavioral safeguards, all detected; restored tests pass.
- runtime-release/results.json: actual HTTP tools, controlled offline provider, 64 requests/traces and 65 reconciled attempts.
- containers-release/containers.json: local persistent Compose evaluation/public checks.
- live-smoke/: two healthy synthetic Gemini attempts, actual tool state and receipts; no extra live attempts.
- dev-proposal-replay-release.json: permitted DEV cached-proposal replay, not fresh model inference or holdout metrics.
- clean-frozen/: final source-only no-cache build, no .env/node_modules.
- render-profile.json: separate offline Render build/health/auth; no persistent mount and no remote deployment verification.
- source-reconciliation.json: final fingerprint, backend parity and other-session commit provenance.
- integrity.json: configured-secret/signature scan and protected starter/results checks.

Intermediate failures and earlier candidate artifacts remain intentionally preserved. They must not be mistaken for final results. Runtime/replay receipts naming earlier full-tree hashes are reconciled through unchanged backend hashes; the final full suite/build name the final fingerprint. Root results.json is historical RC4 scorer output.

The mutation runner writes the fixed docs/audit/mutations directory. Reproduce it in a disposable source copy to preserve these existing receipts. Use fresh output names for other verification commands. AI logs are genuine sanitized exports; the active session's trailing final reply requires a later export and is not fabricated here.

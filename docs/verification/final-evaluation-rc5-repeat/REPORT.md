# RC5 repeat attempt — stopped on provider quota

> Historical failed attempt. The later [resumed run](../final-evaluation-rc5-resumed/status.json) completed healthy official scoring, and root results.json now measures RC5. The statements below describe this earlier stopped attempt.

The user explicitly authorized at most 128 Gemini provider attempts for healthy DEV_TUNE followed by the official 60-thread repeat. This attempt used the frozen RC5 source `b9b520f09ff09cd500dfb58188b1b57c08c9a595402a578dd7e1aee112343103` without application changes.

The DEV stage made **29 actual attempts: 28 successful responses and one HTTP 429 classified quota_exhausted**. The quota circuit breaker prevented seven subsequent provider calls. Consequently, eight of 36 DEV requests were degraded. The healthy gate rejected this run and **the official 60-thread evaluator/scorer never started**.

Known usage is 32,108 prompt tokens plus 6,938 completion tokens = **39,046 known tokens**. The failed 429 returned no usage metadata; its token consumption remains unknown. The configured verification cap was not exhausted; the external provider quota was. Remaining project allowance and its reset time were not available programmatically. No key rotation, quota workaround or further inference was attempted.

Root results.json remains byte-identical to the historical RC4 scorer output, SHA-256 `e557fd6d5bcc21b9469506b4efd60600b338124475fa8283da2b2206edbeb8ae`. It was not relabelled as RC5. The new DEV metrics are partial/degraded diagnostics, not final healthy accuracy. A healthy RC5 official result still requires available provider quota and appropriate authorization.

Artifacts: evaluated-manifest.json, dev-tune.json, dev-tune-tool-state.json, status.json, quota-summary.json, and the captured execution state. The exception handler uses an `official/` capture directory even when DEV fails: its tool-state contains the DEV-stage tickets, and its empty cockpit/receipt collection is **not** a completed official evaluation. There are no official output files or scorer stdout in this run.
   

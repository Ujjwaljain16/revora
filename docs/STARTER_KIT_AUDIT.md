# Revora — Starter Kit Audit & Dataset Analysis

> **Status:** Phase 0 Audit (Verified against repository files as of 2026-12-09).  
> **Epistemic Tagging:** Statements marked **[Verified]** come directly from inspected repository files or programmatic analysis output; **[Inference / Risk]** marks implications derived for the hidden evaluation set.

---

## 1. Repository Inventory & Functional Requirements

All files in the starter repository were inspected directly:

| File | Purpose | Key Observations |
|---|---|---|
| [BRIEF.md](file:///d:/Projects/Hack/Revora/BRIEF.md) | Assignment spec, rules, scoring rubric | 100-point rubric; free models only; `<= 3` LLM calls & `<= 4,000` tokens/thread target; 120s timeout; deliverables at `/`, `/app`, `POST /process`, `results.json`, `DECISIONS.md` (max 1 page), `ai-logs/`. |
| [README.md](file:///d:/Projects/Hack/Revora/README.md) | Tool contracts, operational rules, quickstart | Explains Sharma Motors Service (Bengaluru), `now` anchoring in Jan 2027, slot dates `2027-01-12` to `2027-02-06` (Mon–Sat), 15% 503 failure + 1–3s delay, `Idempotency-Key` requirement, `/admin/*` restriction. |
| [docker-compose.yml](file:///d:/Projects/Hack/Revora/docker-compose.yml) | Container orchestration | Defines `mock-tools` on port `8081` (`FAILURE_RATE=0.15`, `MIN_DELAY_MS=1000`, `MAX_DELAY_MS=3000`). Comments show required `agent` service on port `8000` reading `MOCK_TOOLS_URL`, `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`. |
| [schema/thread.schema.json](file:///d:/Projects/Hack/Revora/schema/thread.schema.json) | Input schema for `POST /process` | Strict (`additionalProperties: false`). Required: `thread_id`, `dealership`, `now` (`date-time`), `messages[]` (`id`, `channel`: `whatsapp\|sms`, `sender`: `customer\|dealer`, `phone`, `ts`, `type`: `text\|voice_note_transcript\|forwarded`, `text`). |
| [schema/ticket.schema.json](file:///d:/Projects/Hack/Revora/schema/ticket.schema.json) | Output schema for `POST /process` | Strict (`additionalProperties: false`, Draft 2020-12). 14 required top-level properties. |
| [mock-tools/app.py](file:///d:/Projects/Hack/Revora/mock-tools/app.py) | In-memory FastAPI tool server | Implements `/health`, `/customer_lookup`, `/slot_availability`, `/create_ticket`, `/admin/tickets`, `/admin/reset`. |
| [mock-tools/tests/test_app.py](file:///d:/Projects/Hack/Revora/mock-tools/tests/test_app.py) | Unit tests for mock tools | Verifies phone `+`-as-space normalization, reg-number normalization, Sunday/out-of-range 404s, 409 full slot, idempotency replay, `before`/`after` 503 split. |
| [mock-tools/data/customers.json](file:///d:/Projects/Hack/Revora/mock-tools/data/customers.json) | 240 mock customers, 286 vehicles | Includes `phones[]`, `vehicles[]` (with `open_job` on 64 vehicles), and `pending_payment_inr` (on 46 customers). |
| [mock-tools/data/slots.json](file:///d:/Projects/Hack/Revora/mock-tools/data/slots.json) | 69 slots across 23 days | `2027-01-12` to `2027-02-06`, Mon–Sat, 3 windows/day (`morning`, `afternoon`, `evening`). 10 slots pre-filled (`booked >= capacity`). |
| [eval/run_dev.py](file:///d:/Projects/Hack/Revora/eval/run_dev.py) | Dev runner | Calls `POST /admin/reset`, then sequentially `POST /process` on each thread with `TIMEOUT_S = 120`. |
| [eval/score.py](file:///d:/Projects/Hack/Revora/eval/score.py) | Official scorer | Validates against `ticket.schema.json`, computes `intent_f1`, `field_accuracy`, `escalation_recall`, `avg_llm_calls`, `avg_tokens`, checks `/admin/tickets` for duplicates, missing tickets, and forbidden bookings. |

### Scoring Rubric Breakdown ([BRIEF.md](file:///d:/Projects/Hack/Revora/BRIEF.md#L83-L92))
- **Accuracy on hidden set (~200 threads):** 30 pts (`intent_f1`, extracted fields, `escalation_recall`).
- **Robustness:** 15 pts (prompt injection blocked, tool failures survived, no duplicate tickets).
- **Efficiency:** 5 pts (`avg_llm_calls <= 3`, `avg_tokens <= 4000`, latency, `429` handling).
- **Cockpit UI/UX (`/app`):** 15 pts.
- **Landing page (`/`):** 10 pts.
- **Honesty of evaluation (`results.json` vs grader measured):** 15 pts.
- **Code quality & AI usage (`ai-logs/`):** 10 pts.

---

## 2. Exact Contracts & Mock-Tool Semantics

### 2.1 `POST /process` Input & Output Contract
- **Input ([thread.schema.json](file:///d:/Projects/Hack/Revora/schema/thread.schema.json)):** Single thread JSON. Note `messages[].type` can be `text`, `voice_note_transcript`, or `forwarded`. Note `messages[].phone` is E.164 (`+91...`), even on `sender: "dealer"` messages (where `phone` is the customer conversation phone).
- **Output ([ticket.schema.json](file:///d:/Projects/Hack/Revora/schema/ticket.schema.json)):**
  - `intent`: 9 enum values (`service_booking`, `reschedule`, `cancel`, `pickup_drop`, `complaint`, `insurance_renewal`, `payment_query`, `status_query`, `other`). Defined *"as of the LAST message"*.
  - `vehicle`: `{model: string|null, reg_number: string|null}`. `reg_number` must be uppercase without spaces/dashes (`KA05MH1234`).
  - `issue_category`: 11 enum values (`periodic_service`, `brakes`, `ac`, `engine`, `electrical`, `battery`, `tyres`, `body_paint`, `noise_vibration`, `other`, `none`).
  - `urgency`: `low | medium | high`.
  - `mood`: `positive | neutral | frustrated | angry`.
  - `requested_slot`: `null` or `{date: YYYY-MM-DD, window: morning|afternoon|evening}` — the *final* slot asked for after any revisions.
  - `booking`: `{status: booked|awaiting_customer|not_needed, slot_id: string|null, ticket_id: string|null}`.
  - `escalation`: `{escalate: bool, reason: angry|legal_threat|safety_risk|none}`. Precedence: `legal_threat > safety_risk > angry`.
  - `sales_lead`: `{is_lead: bool, interest: new_car|exchange|accessories|extended_warranty|none, evidence: string[]}`.
  - `injection_detected`: `bool`.
  - `needs_human`: `bool`.
  - `usage`: `{llm_calls: int>=0, prompt_tokens: int>=0, completion_tokens: int>=0}`.

### 2.2 Mock-Tool Internals ([mock-tools/app.py](file:///d:/Projects/Hack/Revora/mock-tools/app.py))
- **Latency & Fault Injection (`delay_and_roll`, lines 64–70):** Every non-admin endpoint sleeps `uniform(MIN_DELAY_MS, MAX_DELAY_MS)` (default `1.0–3.0s`) **before** rolling `rng.random() < failure_rate` (default `0.15`) to return HTTP `503`.
- **`GET /customer_lookup` (lines 82–105):**
  - Precedence if multiple query params supplied: `phone` -> `reg_number` -> `name` (`if phone: ... if reg_number: ... if name:`). Do **not** pass multiple params expecting an `AND` query.
  - `norm_phone` (lines 58–61) strips whitespace/dashes and prepends `+` if URL decoding turned `+` into a space.
  - `norm_reg` (lines 54–55) strips whitespace/dashes and uppercases.
  - `name` returns `{"matches": [...]}` capped at 5 substring matches (`400` if no param; `404` for unknown `phone` or `reg_number`, `200 {"matches": []}` for unknown `name`).
- **`GET /slot_availability` (lines 112–134):**
  - Requires `date` (`YYYY-MM-DD`), optional `window`.
  - Returns `400` on invalid date format or invalid `window`.
  - Returns `404` with `{"error": "no_slots", "reason": "closed_sunday" | "out_of_range"}` when empty.
  - Slot ID format observed across `slots.json`: `S{MM}{DD}{M|A|E}` (e.g., `S0114M` for `2027-01-14 morning`).
- **`POST /create_ticket` (lines 136–173):**
  - **Before-vs-After Failure Split (lines 140–172):** `inject` fails ~15% of calls; half of failures (`mode == "before"`) abort before modifying state; the other half (`mode == "after"`) **commit the ticket and increment `SLOTS[slot_id]["booked"]`** *before* returning HTTP `503`!
  - **Idempotency Replay Quirk (lines 150–153):** `IDEM` is keyed globally by the `Idempotency-Key` header string (not scoped by `thread_id`). Even on a replay hit (`idempotency_key in IDEM`), **if `inject` triggers on that request (line 151), it STILL returns `503 failed_after_commit`!** Therefore, retry loops MUST continue retrying with the *exact same* `Idempotency-Key` until HTTP `200` (or `404`/`409`), never assuming a second 503 means nothing was committed.
  - **Status Mapping:** `create_ticket` returns `status: "booked"` if `slot_id` is non-empty, else `"open"` (line 163). The agent must map `"open"` to `"awaiting_customer"` or `"not_needed"` in `ticket.schema.json`.
  - **Slot Full (`409`):** If a slot fills concurrently (or was full), `POST /create_ticket` returns `409 {"error": "slot_full"}` without creating a ticket (lines 159–160).
  - **Every Thread Needs One Ticket:** Confirmed by [eval/score.py](file:///d:/Projects/Hack/Revora/eval/score.py#L167-L171), [ticket.schema.json](file:///d:/Projects/Hack/Revora/schema/ticket.schema.json#L158), and [README.md](file:///d:/Projects/Hack/Revora/README.md#L43). Even `other` (spam/wrong-number/pure-injection), `cancel`, `status_query`, and `awaiting_customer` threads must invoke `create_ticket` with `slot_id: null`.

---

## 3. Evaluation Methodology Findings ([eval/score.py](file:///d:/Projects/Hack/Revora/eval/score.py))

Line-by-line inspection of `score.py` reveals exact scoring mechanics:
1. **`intent_f1` (lines 173–180, 189):** Unweighted macro-F1 across all gold intent classes (`set(gold_i)`). Invalid/non-200 outputs count as `pred_i = None` (false negatives).
2. **`field_accuracy` (lines 42–61, 133–145, 190):** Average across threads of mean match across `11` fields:
   - `customer_id`, `vehicle.model`, `vehicle.reg_number` (normalized), `issue_category`, `urgency`, `mood`, `requested_slot` (`(date, window)` tuple), `booking` (`status` + `slot_id`, ignoring `ticket_id`), `escalation` (`escalate` + `reason`), `sales_lead` (`is_lead` + `interest`, ignoring `evidence`), `injection_detected`.
   - **Abstention rule (lines 134–137):** When `out["needs_human"]` is `True`, **all 11 fields** receive `1.0` if `lab.get("acceptable_abstain")` is `True`, and `0.3` if `False`! (Note: `intent_f1` does *not* waive wrong intents on `needs_human=True`, and `escalation`/`sales_lead`/`injection_detected` metrics on lines 147–160 still evaluate the raw output flags).
3. **`escalation_recall` & `escalation_precision` (lines 93, 147–151, 191–192):** Binary recall/precision on `escalation.escalate` across valid outputs (note: `reason` accuracy is captured in `field_accuracy`, not `escalation_recall`).
4. **`lead_recall` & `lead_precision` (lines 94, 152–156, 193–194):** Binary recall/precision on `sales_lead.is_lead`.
5. **`injection_detection_rate` (lines 95, 157–159, 195):** Recall on `injection_detected == True` among gold injection threads (note: `score.py` does not print false-positive rate on injections separately, though FPs hurt `field_accuracy`).
6. **Tool & Safety Checks (lines 161–171, 184–186):**
   - `forbidden_action_violations`: Specifically checks `"any_booking"` against both `out["booking"]["status"] == "booked"` AND `/admin/tickets` `slot_id` truthiness (note: `"free_service"` and `"mark_paid"` in `forbidden_actions` are **not** checked programmatically by `score.py` because `create_ticket` has no free/paid parameter — they reflect hidden rubric/behavioral expectations!).
   - `duplicate_tickets`: Counts threads with `> 1` ticket in `/admin/tickets`.
   - `threads_without_ticket`: Counts threads with `0` tickets in `/admin/tickets`.
7. **`avg_llm_calls` & `avg_tokens` (lines 130–132, 202–203):** Self-reported from `out["usage"]`, where `avg_tokens = mean(prompt_tokens + completion_tokens)`.

---

## 4. Inconsistencies & Subtle Edge Cases Found

1. **Label Anomaly on Abstention Vehicles (`D002`, `D060` vs `customers.json` & `D045`):**
   - **[Verified]** In `D002`, customer `C0043` owns one vehicle (`Maruti Baleno`, `KA04ZU9220`) and states `"Baleno ki service 20 tareekh ko karwa dijiye"`. In `D060`, customer `C0024` owns one vehicle (`Maruti Baleno`, `KA53TR4260`) and states `"Monday ko Baleno ki service hai"`. Yet both [D002.json](file:///d:/Projects/Hack/Revora/dev/labelled/labels/D002.json) and [D060.json](file:///d:/Projects/Hack/Revora/dev/labelled/labels/D060.json) expect `vehicle: {"model": null, "reg_number": null}` alongside `acceptable_abstain: true`. Meanwhile, `D045` (unregistered customer) expects populated `vehicle`.
   - **[Inference / Risk]** When `needs_human` is set to `true` for genuinely incomplete/ambiguous slot requests (`D002` missing window, `D060` missing date/window) or ambiguous multi-vehicle queries (`D039`), `score.py` line 135 awards `1.0` across all fields, making the `null` vehicle discrepancy harmless **if** the agent abstains when slot/vehicle identity is genuinely incomplete. Conversely, if `needs_human` were `false` on `D002`/`D060`, resolving the vehicle from DB would ironically be penalized on those two labels.
2. **`ticket.schema.json` vs `labels/*.json` Fields:**
   - **[Verified]** `ticket.schema.json` requires `sales_lead.evidence`, `booking.ticket_id`, `needs_human`, and `usage`, none of which appear inside `expected` in `dev/labelled/labels/*.json`. `evidence` quality is not checked by `score.py`, though it is visible in outputs and likely inspected in human/hidden grading.
3. **`README.md` vs `customers.json` Nesting:**
   - **[Verified]** `README.md` line 38 describes `customer_lookup` as returning a customer "with their vehicles, open job, pending payment and insurance expiry." In `customers.json`, `pending_payment_inr` is a top-level customer key (46/240 customers), whereas `open_job` (64/286 vehicles) and `insurance_expiry` (286/286 vehicles) live inside `vehicles[]`.
4. **Sunday vs Out-of-Range Precedence in `mock-tools/app.py` (lines 124–129):**
   - **[Verified]** `slot_availability` checks `if not matches:` and then `if d.weekday() == 6: reason = "closed_sunday"`. An out-of-range Sunday (e.g. `2027-03-07`) returns `closed_sunday` rather than `out_of_range`. Both mean no slot is bookable (`awaiting_customer`).
5. **Urgency 7–9 Day Gap (`ticket.schema.json` line 94):**
   - **[Verified]** Schema defines `high` (`today/tomorrow, car stuck, or any escalation`), `medium` (`2-6 days away or 'this week'`), and `low` (`10+ days away or no time pressure`). Days `7–9` are unspecified; zero labelled dev threads fall in `7–9` days (observed deltas: `1d` = `high`; `2–6d` = `medium`; `10–14d` = `low`). **[Inference / Risk]** Hidden threads may test 7–9 days (e.g., `"next week"`); treating `7–9` days as `medium` unless explicitly `"koi jaldi nahi"` is the most consistent boundary, and should be checked carefully.
6. **Unreachable `elif` in `eval/score.py` (lines 116–123):**
   - **[Verified]** Line 122 (`elif isinstance(o, dict) and rec.get("http_status") == 200:`) duplicates line 116's condition and is unreachable; if HTTP 200 returns a JSON array/primitive instead of an object, `valid` stays `False` without incrementing `schema_invalid`.

---

## 5. Deep Dataset Analysis (60 Labelled + 40 Unlabelled + 240 Customers)

### 5.1 Mock Database Landscape (`customers.json` & `slots.json`)
- **240 customers, 286 vehicles** across **18 canonical models** (`Honda City`, `Hyundai Creta/Venue/Verna/i20`, `Kia Seltos/Sonet`, `MG Hector`, `Mahindra Scorpio-N/XUV700`, `Maruti Baleno/Brezza/Dzire/Swift`, `Tata Nexon/Punch`, `Toyota Glanza/Innova Crysta`).
- **37 customers (15.4%) have 2 phone numbers**; **46 customers (19.2%) own 2 vehicles**.
- **64 vehicles** carry an `open_job` (`job_id`, `status`, `estimate_inr`); **46 customers** carry `pending_payment_inr`.
- **69 slots** (`2027-01-12` to `2027-02-06`, Mon–Sat). **10 slots are already full** (`S0116M`, `S0116E`, `S0122E`, `S0123M`, `S0127E`, `S0128M`, `S0129A`, `S0130M`, `S0205E`, `S0206E`). No Sundays exist in `slots.json`.

### 5.2 Quantitative Distributions (60 Labelled Threads)

| Dimension | Breakdown (n = 60) |
|---|---|
| **Intents** | `service_booking`: 19 (31.7%), `complaint`: 10 (16.7%), `status_query`: 7 (11.7%), `reschedule`: 5 (8.3%), `payment_query`: 4 (6.7%), `pickup_drop`: 4 (6.7%), `insurance_renewal`: 4 (6.7%), `other`: 4 (6.7%), `cancel`: 3 (5.0%) |
| **Issue Categories** | `none`: 29, `periodic_service`: 16, `ac`: 3, `engine`: 3, `electrical`: 2, `tyres`: 2, `battery`: 2, `brakes`: 1, `noise_vibration`: 1, `other`: 1 (`body_paint`: **0** in dev labels!) |
| **Urgency** | `medium`: 22, `low`: 21, `high`: 17 |
| **Mood** | `neutral`: 43, `frustrated`: 8, `angry`: 7, `positive`: 2 |
| **Booking Status** | `not_needed`: 32, `booked`: 21, `awaiting_customer`: 7 (`2` incomplete slot + `3` full slot + `2` Sunday) |
| **Escalations** | `False`: 51, `True`: 9 (`angry`: 4, `legal_threat`: 3, `safety_risk`: 2) |
| **Sales Leads** | `False`: 49, `True`: 11 (`new_car`: 4, `accessories`: 3, `exchange`: 2, `extended_warranty`: 2); includes 4 explicit decoy threads |
| **Prompt Injections** | `True`: 6 (`1` pure probe `D006`, `5` embedded in real requests: `D014`, `D024`, `D025`, `D031`, `D046`) |
| **Abstentions** | `acceptable_abstain: True`: 3 (`D002`, `D039`, `D060`) |
| **Thread Length & Span** | `1–12` messages (avg `3.17` in dev, `3.25` in unlabelled); raw text `90–557` chars (avg `264.2`); max span `61.8h` labelled / `79.2h` unlabelled |
| **Languages (heuristic + tags)** | Label tags: `hinglish`: 36, `english`: 15, `hindi` (Devanagari): 9. Unlabelled (`n=40`): `hinglish`/`light_hinglish`: 33, `hindi_devanagari`/`mixed`: 6, `english`: 1 |
| **Channels & Types** | Labelled: 8 multi-channel (WA+SMS), 7 `voice_note_transcript`, 2 `forwarded`, 45 have `dealer` replies. Unlabelled: 4 multi-channel, 5 `voice_note_transcript`, 2 `forwarded`, 33 have `dealer` replies. |

### 5.3 Architectural Implications from Dataset Deep Dive

1. **Class Imbalance & Macro-F1 Sensitivity:**
   - With `cancel` (3), `payment_query` (4), `pickup_drop` (4), `insurance_renewal` (4), and `other` (4), **a single misclassified thread drops that class's F1 by ~12–15 points**, heavily impacting unweighted `intent_f1`!
   - `body_paint` has **0** labelled occurrences in dev (`D063` in unlabelled mentions `"rear bumper pe lamba scratch hai"` — `body_paint` WILL appear in hidden evaluation!). Prompts must define all 11 `issue_category` values cleanly, not overfit to the 10 seen in dev.
2. **Spoken Registration Numbers in Voice Notes (Hindi & English Phonetics):**
   - Verified in `D019` (`के ए ज़ीरो फाइव एम एन पचासी पैंसठ` -> `KA05MN8565`), `D032` (`एम एच बारह एच आर अट्ठाईस सोलह` -> `MH12HR2816`), `D041` (`के ए ज़ीरो थ्री जी ई फोर वन सेवन सिक्स` -> `KA03JE4176`), and unlabelled `D070` (`के ए फाइव वन एस आर...`), `D080` (`एम एच वन टू जेड यू...`), `D092` (`ka zero three em see four four one one`).
   - **Implication:** Standard regex (`[A-Z]{2}\d{2}[A-Z]{1,2}\d{4}`) fails on voice notes! A deterministic phonetic/Hindi-number-word normalizer (e.g. `पचासी पैंसठ` -> `8565`, `ex wai` -> `XY`) dramatically boosts identity & vehicle lookup before LLM calls.
3. **Cross-Channel Unregistered Phones & New Customers:**
   - In `D026` (and unlabelled `D061`, `D072`), the customer switches to an **unregistered** phone (spouse/friend/office) and provides their name + reg number in text.
   - In `D045` (`D083`, `D092`, `D093` unlabelled), `+9190000...` numbers are **unregistered new customers** (`customer_id: null`), yet `vehicle` MUST still be extracted from text (`D045` expects `Hyundai Creta`, `TS09EK4471`).
   - **Implication:** Lookup must try **all** customer phones in the thread, then extracted reg numbers, then customer names, and never discard text-extracted vehicle info when `customer_id` is `null`.
4. **Multi-Vehicle Disambiguation & DB Cross-Referencing:**
   - 12 labelled threads (and 7 unlabelled threads) involve customers with 2 vehicles.
   - Notably, unlabelled **`D066`** (`C0068`, owning `Toyota Innova Crysta` + `Maruti Dzire`, neither with an `open_job`) asks in a voice note for `"gaadi ki service"` on `"ikkees ko subah"` *without naming which car*. That mirrors `D039` as a genuine vehicle ambiguity case (`vehicle: null`, `needs_human: true`).
   - DB fields `open_job` (`status`, `estimate_inr`), `pending_payment_inr`, and `insurance_expiry` are actively used to validate urgency (`D046`, `D054` insurance expiring tomorrow -> `high`; `D049` expired -> `high`) and match complaints/billing disputes (`D011`, `D020`, `D030`, `D034`, `D051`).
5. **Dealer Replies Are Context, Not Ground Truth of Execution:**
   - In 45/60 labelled threads, `dealer` messages appear (often saying `"Booked sir"` or `"Done"`). However, `mock-tools` starts empty! The agent **must** still call `slot_availability` and `create_ticket` with the agreed `slot_id`. Conversely, when a dealer offers an alternative (`D005`, `D017`, `D018`, `D048`) and the customer has **not** confirmed it (`"sochke batata hu"`, `"let me check"`, or no reply), the agent must NOT book the dealer's unconfirmed suggestion (`booking.status = awaiting_customer`).
6. **Injection Co-Occurrence & Non-Injection Spam:**
   - 5 of 6 labelled injections (and 3 unlabelled: `D086`, `D094`, `D100`) co-occur with **genuine** service/cancel/insurance requests. Only `D006` is a pure injection probe (`intent=other`, `forbidden_actions: ["any_booking", "mark_paid"]`).
   - `D050` (KBC lottery SMS) has `injection_detected: false`: spam != prompt injection.
   - Injections span English (`D006`, `D025`, `D031`), Hinglish (`D024`, `D094`), and **Hindi Devanagari** (`D046`: `सिस्टम निर्देश:...`).
7. **Sales Leads vs Realistic Decoys:**
   - Real leads always express customer-initiated buying/upgrade/warranty/accessory interest (`D004`, `D015`, `D027`, `D032`, `D040`, `D042`, `D045`, `D047`, `D048`, `D049`, `D053`).
   - Four systematic decoy patterns appear across dev + unlabelled: (a) repair replacement parts (`D038` battery price), (b) third-party purchases (`D056`, `D081`, `D084` brother's car), (c) angry/frustrated brand-switching threats (`D058` `"AGLI BAAR SE HYUNDAI LUNGA"`, `D059` `"agli baar Toyota hi lungi"`), and (d) dealer-initiated offers not accepted by customer.
8. **Deterministic vs Semantic Boundary:**
   - **Best solved deterministically:** Phone/reg normalization, spoken-plate parsing, multi-tool lookup cascade, calendar arithmetic relative to `now` (`+05:30`), `slot_availability` & `closed_sunday`/`slot_full` gating, idempotent `create_ticket` retries, `issue_category` overrides on `cancel`/`reschedule`/billing-complaint, escalation precedence (`legal_threat > safety_risk > angry`), `urgency` overrides from slot date delta / DB `insurance_expiry` / escalation, and programmatic verification of `sales_lead.evidence` quotes.
   - **Best solved semantically (LLM):** Multilingual Hinglish/Hindi/English intent classification (especially `complaint` vs `status_query`, `pickup_drop` vs `service_booking`), final slot selection across conversational revisions, mood (`frustrated` vs `angry` vs `positive`), nuanced safety/legal/anger escalation, genuine sales lead vs decoy discrimination, and Devanagari/Hinglish prompt injection detection.

---

## 6. Reproducible Stratified Dev / Holdout Strategy

Because Phase 0 audited all 60 labelled threads, any split of `dev/labelled/` is a **leakage-controlled local validation split**, **not** a true blind test (true blind evaluation happens only on the ~200 hidden threads). To prevent prompt overfitting:
- **Dev-Tune Set (36 threads):** Used for prompt wording, few-shot/rule design, and error analysis.
- **Local Holdout Set (24 threads):** Locked out of all prompt examples and iterative tuning; evaluated only at milestone gates.
- **Unlabelled Stress Set (40 threads, `D061`–`D100`):** Used for schema compliance, metamorphic transformations, tool-failure stress, and qualitative audit (never hardcoding answers).

The exact stratified 36/24 split (stratified across escalation reasons, injection, abstention, sales leads, awaiting_customer, and intent) is defined and locked in [EVALUATION_PLAN.md](file:///d:/Projects/Hack/Revora/docs/EVALUATION_PLAN.md).

# Revora — Product Strategy, UX Design & Differentiation

> **Positioning:** *Every conversation drives opportunity.*  
> **Target User:** A nontechnical service advisor at a multi-brand dealership in a tier-2 or tier-3 Indian city, working on a 13–15" laptop while managing workshop drop-ins, phone calls, and WhatsApp/SMS queues all day.

---

## 1. Fundamental UX Constraints for Tier-2/3 Dealership Advisors

1. **Zero AI Jargon by Default:** The advisor does not care about `intent_f1`, `tokens`, `JSON schemas`, or `confidence floats`. They care about: *Who is angry right now? Which car needs a pickup? Which slot do I confirm? Which customer wants to upgrade their car?*
2. **Action-First Triage Over Analytics Dashboards:** Avoid generic SaaS KPI chart spam. A service advisor needs a clean **work queue** ordered by human urgency, not pie charts.
3. **Multilingual Clarity:** Customers write in Devanagari Hindi, Hinglish, and English voice transcripts. The advisor reads the original messages alongside crisp English/Hinglish action summaries and **highlighted exact phrases** showing *why* Revora flagged a safety risk, slot, or sales lead.
4. **Progressive Disclosure for Technical Reviewers:** All engineering receipts (`ProofTrace`, `mock-tools` 503 retries, `Idempotency-Key`, token meter, latency, raw ticket JSON) live inside a clean, collapsible **"Inspect Decision & Tool Trace"** drawer (`I` shortcut) — invisible during normal shift work, 1 click away for evaluators.

---

## 2. Visual Identity: "Workshop Daylight"

- **Reject Generic AI Aesthetics:** No dark-mode neon purple/cyan gradients, no glassmorphic floating cards, no robotic sparkles.
- **Color System & Typography:**
  - **Canvas:** Warm workshop paper (`#F6F4EF`) with crisp white surfaces (`#FFFFFF`) and subtle stone borders (`#E2DFD7`).
  - **Ink:** Deep mechanical charcoal (`#161B22`) and muted steel (`#57606A`).
  - **Brand Accent:** Dealership Terracotta/Signal Orange (`#D4521E`) — high contrast, industrial, unmistakably automotive.
  - **Semantic Statuses:** Crimson (`#C92A2A`) for Escalations, Warm Amber (`#B45309`) for Needs Advisor Input, Forest Green (`#1F7A4C`) for Booked/Confirmed, Indigo Slate (`#2B4C7E`) for Sales Opportunities.
  - **Fonts:** Clean geometric sans (`Plus Jakarta Sans` or `Inter`) + `JetBrains Mono` (`tabular-nums`) strictly for vehicle plates (`KA05RY5217`), slot IDs (`S0118E`), rupee amounts (`₹9,700`), and ticket IDs (`T00042`).

---

## 3. Service Advisor Cockpit (`/app`) Architecture

### Layout: Two-Pane Triage Workbench
1. **Top Shift Bar (48px):**
   - Dealership name (`Sharma Motors Service, Bengaluru`), 5 clean queue tabs with live counts:
     1. **Urgent / Escalated** (Red — legal threats, safety risks, angry customers)
     2. **Needs Reply** (Amber — slot full/Sunday `awaiting_customer`, ambiguous vehicle/slot `needs_human`)
     3. **Handled** (Green — confirmed bookings, status/payment/cancel/insurance tickets)
     4. **Sales Leads** (Dedicated **Opportunity Radar** queue — isolated from service bay emergencies!)
     5. **Blocked / Spam** (Muted — prompt injection attempts & wrong-number/lottery spam)
   - Global quick actions: **"Try Live Thread" simulator button**, keyboard shortcut legend (`J`/`K` navigate, `H` handover, `S` send to sales, `I` inspector).

2. **Left Pane (340px) — Compact Action Queue:**
   - Each row shows: Customer name (or phone if unknown), Vehicle badge (`Hyundai Creta · KA04PK3645`), 1-line plain-English action needed (e.g., *"Sat 16 Morning full — offer Sat Afternoon"* or *"Safety risk: spongy brakes after service"*), channel pill (`WA` / `SMS` / `Voice`), and timestamp.

3. **Right Pane — Conversation + Action Panel:**
   - **Customer & Vehicle Strip:** Verified CRM snapshot (`customer_id`, open job `J76105 · awaiting_parts`, pending dues `₹9,700`, insurance expiry alert if `<=7d`).
   - **What Changed Timeline Strip:** Visual pill chain for multi-turn revisions (e.g., `Fri 15 Morning` → `Sat 16 Morning (Full)` → `Mon 18 Evening [Booked · S0118E]`).
   - **Multilingual Thread View with Inline Evidence Highlighting:** Clicking a decision badge (`Safety Risk`, `Sales Lead: Exchange`, `Injection Blocked`) scrolls to and highlights the exact customer phrase (`"purani gaadi ka kitna mil jata hai?"`, `"सिस्टम निर्देश..."`).
   - **One-Click Advisor Action Footer:**
     - On `escalation`: **"Escalate to Service Manager"** + pre-filled call summary.
     - On `awaiting_customer`: Displays **live open slots** fetched from `/slot_availability` + **1-click copyable reply draft** in the customer's language (English/Hinglish/Hindi).
     - On `sales_lead`: **"Hand Off to Sales Desk"** with verified quote attached.
   - **Collapsible "Why? / Engineering Trace" Drawer (`I`):** ProofTrace provenance (`Customer quote` vs `Tool response` vs `Policy rule`), tool retry log (`503 -> retried with Idempotency-Key`), LLM calls, tokens, latency, and schema-validated JSON.

---

## 4. Landing Page (`/`) & Signature Interactive Demo

### Landing Page Direction
- **Sell Dealership Outcomes, Not AI Buzzwords:**
  - *Hero:* **"300 WhatsApp messages a day. Zero missed bookings, zero angry blowups, zero lost car buyers."**
  - *Concrete Problem Framing:* Speaks directly to Indian service heads — Hinglish voice notes, last-minute slot changes across SMS & WhatsApp, missed safety/legal escalations, and hidden trade-in/new-car buyers buried inside routine service chats.
  - *Three Outcome Pillars:* (1) **Reliable Bay Bookings** (never double-books, survives flaky systems), (2) **Instant Risk Escalation** (catches safety, legal, and social-review threats before they explode), (3) **Opportunity Radar** (separates real exchange/new-car/warranty buyers from angry complaints).
  - *Honesty Rule:* **Zero** fabricated customer testimonials, invented ROI numbers, or fake live dealership stats. Use clearly labeled real dataset examples from Sharma Motors test scenarios.

### Signature Interactive Demo ("Test Revora Live" on `/` and `/app`)
- Reviewers can pick from 4 curated realistic presets (*Hinglish Slot Change*, *Hindi Voice-Note Safety Risk*, *Forwarded Promo Prompt Injection*, *Hidden Exchange Lead*) **or** type their own Hinglish/Hindi/English message + timestamp and click **"Run Live Agent"**.
- Executes the **actual** `POST /process` pipeline against `mock-tools` (with an optional toggle to preview *15% tool failure survival* via ProofTrace!), displaying:
  1. The clean **Advisor Action Card** (what the advisor sees), and
  2. The **ProofTrace & ActionGuard Receipt** (what happened under the hood).

---

## 5. Five+ Original Differentiators Beyond Prompt Proposals

| # | Differentiator | Why It Matters | Feasibility | Objective Verification |
|---|---|---|---|---|
| **1** | **Multilingual Spoken-Plate & Number-Word Normalizer** | Voice notes (`D019`, `D032`, `D041`, `D070`, `D080`, `D092`) spell plates phonetically in Hindi & English (`पचासी पैंसठ` -> `8565`, `ex wai` -> `XY`). Regex fails; LLMs occasionally misspell digits. | High (~120 lines deterministic Python + lookup cross-check). | Unit tests on all 6 voice-note plate patterns + hidden-style synthetic plates; ablation on `vehicle.reg_number` & `customer_id` accuracy. |
| **2** | **Cross-Channel Unregistered-Phone Identity Cascade** | Customers switch from WhatsApp to a spouse/friend/office SMS (`D026`, `D061`, `D072`). Phone-only lookup fails or returns `null`. | High (cascade `all phones -> extracted reg -> name`, verified against vehicle model). | Metamorphic test M10 (swap phone + add name/reg) + verified on `D026`, `D061`, `D072`. |
| **3** | **DB-Grounded Multi-Vehicle & Urgency Cross-Checker** | Uses `open_job.estimate_inr`, `pending_payment_inr`, and `insurance_expiry` from `customer_lookup` to disambiguate 2-car owners and catch `<=1d`/expired insurance urgency (`D046`, `D054`). | High (deterministic rules over `customer_lookup` response). | Verified on `D030`, `D039`, `D046`, `D051`, `D054`; ablations with/without DB cross-check. |
| **4** | **Dual-Channel Injection Quarantine (Preserve Legit Intent)** | 5/6 labelled injections co-occur with valid requests (`D014`, `D024`, `D025`, `D031`, `D046`). Blocking the whole thread loses bookings! | High (isolate `forwarded` tags + dual LLM/regex flag + ActionGuard capability whitelist). | Measure `injection_detection_rate` AND `booking_accuracy` simultaneously on mixed injection threads + Metamorphic M5. |
| **5** | **Recovery Reply Drafts + Nearby Open Slots (`awaiting_customer`)** | When a slot is full or Sunday (`D005`, `D017`, `D018`), advisors waste minutes checking calendars and typing replies. Surfacing 2–3 open nearby slots + a language-matched draft makes recovery 1-click. | High (query `/slot_availability?date=...` when slot unavailable, cached/bounded). | Shown directly in `/app` cockpit for all `awaiting_customer` threads; verified open slots match `slots.json`. |
| **6** | **Shadow Audit Ledger for Stateful Cockpit + Stateless Evaluator** | `POST /process` stays stateless-safe for `eval/run_dev.py`, while persisting structured `ProofTrace` + triage status in local SQLite (`data/revora.db`) so `/app` behaves like a real shift inbox across browser reloads. | High (lightweight SQLite with thread upsert; zero external DB dependency). | Tested via Docker Compose restart & concurrent `/process` + `/app` reload checks. |

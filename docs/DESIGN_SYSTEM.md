# Revora — Workshop Daylight Design System

> **Design Philosophy:** Calm, high-contrast automotive service workbench built for nontechnical dealership advisors on `1366×768` laptops over full 9-hour shifts. Rejects dark-mode neon gradients, glassmorphism, decorative KPI charts, and developer jargon.

---

## 1. Color Tokens ([tokens.css](file:///d:/Projects/Hack/Revora/frontend/src/styles/tokens.css))

| Role | Token | Hex | Usage |
|---|---|---|---|
| Canvas | `--bg-canvas` | `#F6F4EF` | Warm workshop paper workspace background |
| Primary Surface | `--bg-surface` | `#FFFFFF` | Queue rows, panels, conversation cards, modals |
| Subtle Surface | `--bg-subtle` | `#FAF9F5` | Tab bar, dealer replies, metadata headers |
| Borders | `--border-stone` / `--border-strong` | `#E2DFD7` / `#CBC6BA` | Crisp hairline boundaries instead of heavy shadows |
| Primary Ink | `--ink-primary` | `#161B22` | Headlines, message text, primary data |
| Secondary Text | `--ink-secondary` | `#57606A` | Action summaries, timestamps, metadata labels |
| Brand Terracotta | `--brand-terracotta` | `#D4521E` | Selected row rail, primary CTAs, focus rings |
| Urgent Escalation | `--status-urgent` | `#C92A2A` | Safety risk, legal threat, angry customer |
| Waiting / Safe Mode | `--status-waiting` | `#B45309` | `awaiting_customer`, recovery workspace, Safe Mode |
| Confirmed Booking | `--status-confirmed` | `#1F7A4C` | Confirmed bay bookings (`booked`) |
| Sales Opportunity | `--status-sales` | `#2B4C7E` | Isolated Opportunity Radar badges & actions |

---

## 2. Typography & Script Support

- **Interface Font Stack:** `"Inter", "Plus Jakarta Sans", "Noto Sans Devanagari", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif` — ensures crisp rendering across English, Hinglish, and Hindi Devanagari.
- **Technical & Tabular Monospace:** `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` with `font-variant-numeric: tabular-nums` applied strictly to registration plates (`KA51JX1253`), slot IDs (`S0118M`), ticket IDs (`T00001`), queue counters, and inspector timings.
- **Motion & Accessibility:** `prefers-reduced-motion` collapses transitions; clear keyboard focus rings (`2px solid #D4521E`); full keyboard navigation (`J`/`K`, `H`, `S`, `I`, `/`, `N`, `Escape`) with input-focus suppression.

---

## 3. Progressive Disclosure Discipline

- Default workspace displays **advisor language only** (`"Escalate immediately to service manager — vehicle safety risk"` instead of internal enums).
- Technical provenance (`model_id`, `prompt_version`, token counts, latency, `FlightEvent[]`, raw `TicketOutput` JSON) lives behind the collapsible **Flight Recorder Inspector** (`I` key).

import { AlertTriangle, ArrowRight, CheckCircle2, ShieldAlert, TrendingUp, Wrench } from "lucide-react";
import { useState } from "react";
import { segmentTextWithEvidence } from "../../utils/formatters";
import {
  DESK_FEATURE_TABS,
  INDIA_LANGUAGE_EXAMPLES,
  INTERACTIVE_SIGNAL_OPTIONS,
  INTERACTIVE_STORY_MESSAGES,
  RELIABILITY_SCENARIOS,
} from "./LandingData";

export function RevoraLogoMark() {
  return (
    <svg width="28" height="28" viewBox="0 0 28 28" fill="none" aria-hidden="true">
      <rect width="28" height="28" rx="6" fill="#161B22" />
      <path d="M8 20V8H15.2C18.2 8 20 9.6 20 12.2C20 14.3 18.8 15.8 16.7 16.3L20.4 20H16.9L13.6 16.6H11.1V20H8ZM11.1 14H14.8C16.2 14 17 13.3 17 12.2C17 11.1 16.2 10.5 14.8 10.5H11.1V14Z" fill="#F6F4EF" />
      <circle cx="22.5" cy="7.5" r="2.5" fill="#D4521E" />
    </svg>
  );
}

export function LandingHeader({ onOpenApp }: { onOpenApp: () => void }) {
  return (
    <header className="landing-nav">
      <div className="landing-nav-inner">
        <a href="#top" className="landing-brand">
          <RevoraLogoMark />
          <span className="landing-brand-text">
            <span className="landing-brand-wordmark">REVORA</span>
            <span className="landing-brand-tagline">Every conversation drives opportunity</span>
          </span>
        </a>

        <nav className="landing-nav-links" aria-label="Page sections">
          <a href="#signal-lens">Signals</a>
          <a href="#languages">Languages</a>
          <a href="#service-desk">Service Desk</a>
          <a href="#reliability">Reliability</a>
          <a href="#live-demo">Live Demo</a>
        </nav>

        <div className="landing-nav-actions">
          <a href="#live-demo" className="l-btn l-btn-sm hide-mobile">
            Explore live demo
          </a>
          <button type="button" className="l-btn l-btn-primary l-btn-sm" onClick={onOpenApp}>
            Open Service Desk <ArrowRight size={14} aria-hidden="true" />
          </button>
        </div>
      </div>
    </header>
  );
}

export function HeroSection({ onOpenApp }: { onOpenApp: () => void }) {
  return (
    <section id="top" className="hero-section">
      <div className="landing-container">
        <div className="hero-grid">
          <div>
            <span className="l-eyebrow">Automotive Service Intelligence · Built for Indian Dealerships</span>
            <h1 className="l-h1">Your next car sale is hiding in a service message.</h1>
            <p className="l-lead">
              Hundreds of conversations. Changing appointments. Frustrated customers. Hidden buyers. One intelligent
              service desk that brings it all together.
            </p>

            <div className="hero-cta-row">
              <button type="button" className="l-btn l-btn-primary" onClick={onOpenApp}>
                Experience Revora <ArrowRight size={16} aria-hidden="true" />
              </button>
              <a href="#live-demo" className="l-btn">
                Explore live demo
              </a>
            </div>

            <div className="hero-spec-strip" aria-label="Core capabilities">
              <div className="hero-spec-item">
                <strong>Multilingual &amp; Hinglish</strong>
                English, Hinglish, Devanagari, and voice-note transcripts.
              </div>
              <div className="hero-spec-item">
                <strong>Verified Side Effects</strong>
                Slot availability and tickets owned by deterministic rules.
              </div>
              <div className="hero-spec-item">
                <strong>Zero-Missed Handovers</strong>
                Urgent safety &amp; legal risks rank ahead of routine sales.
              </div>
            </div>
          </div>

          <aside className="dispatch-card" aria-label="Sample workshop dispatch card">
            <div className="dispatch-card-head">
              <strong style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Wrench size={13} color="#D4521E" aria-hidden="true" />
                WORKSHOP DISPATCH TRANSLATION
              </strong>
              <span className="mono" style={{ color: "var(--ink-secondary)" }}>
                WhatsApp · Illustrative
              </span>
            </div>

            <div className="dispatch-msg">
              <div className="dispatch-msg-meta">
                <span>Customer · Kia Sonet (KA03...)</span>
                <span>09:42 IST</span>
              </div>
              <div className="dispatch-msg-text">
                &ldquo;Kal subah nahi, Thursday afternoon 2 baje slot milega? Aur Sonet ka brake pedal soft lag raha
                hai — vaise nayi Seltos exchange mein kitna offer chal raha hai?&rdquo;
              </div>
            </div>

            <div className="dispatch-rails">
              <div className="dispatch-signal-row urgent">
                <div>
                  <div className="dispatch-signal-label">Priority 1 · Safety Signal</div>
                  <div className="dispatch-signal-value">Soft brake pedal complaint flagged</div>
                </div>
                <span className="badge urgent">Advisor Call</span>
              </div>

              <div className="dispatch-signal-row waiting">
                <div>
                  <div className="dispatch-signal-label">Priority 2 · Corrected Appointment</div>
                  <div className="dispatch-signal-value">Thursday afternoon (replaces tomorrow)</div>
                </div>
                <span className="badge waiting">Verify Slot</span>
              </div>

              <div className="dispatch-signal-row sales">
                <div>
                  <div className="dispatch-signal-label">Priority 3 · Opportunity Radar</div>
                  <div className="dispatch-signal-value">Vehicle exchange inquiry: New Seltos</div>
                </div>
                <span className="badge sales">Sales Desk</span>
              </div>
            </div>
          </aside>
        </div>
      </div>
    </section>
  );
}

export function InteractiveSignalDemo() {
  const [activeSignalId, setActiveSignalId] = useState<string>(INTERACTIVE_SIGNAL_OPTIONS[0].id);
  const activeSignal =
    INTERACTIVE_SIGNAL_OPTIONS.find((s) => s.id === activeSignalId) ?? INTERACTIVE_SIGNAL_OPTIONS[0];

  return (
    <section id="signal-lens" className="l-section">
      <div className="landing-container">
        <span className="l-eyebrow">Evidence Lens Demonstration</span>
        <h2 className="l-h2">The opportunity inside every message</h2>
        <p className="l-lead">
          Select a signal to trace exact customer phrasing back to the decision — without inventing unverified booking
          confirmations.
        </p>

        <div className="lens-demo-grid">
          <div className="demo-thread-box" aria-label="Sample multilingual workshop thread">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 12 }}>
              <strong>Swift KA05MN4410 · Multi-Turn Service Thread</strong>
              <span className="mono" style={{ color: "var(--ink-secondary)" }}>
                Illustrative Example
              </span>
            </div>

            {INTERACTIVE_STORY_MESSAGES.map((msg) => {
              const isTargetMsg = msg.id === activeSignal.msgId;
              const isSupersededMsg = Boolean(
                activeSignal.supersededQuote && msg.text.includes(activeSignal.supersededQuote),
              );

              let content: React.ReactNode = msg.text;
              if (isTargetMsg) {
                const segs = segmentTextWithEvidence(msg.text, msg.id, {
                  msg_id: msg.id,
                  speaker: msg.sender,
                  exact_quote: activeSignal.highlightQuote,
                  referenced_field: activeSignal.id,
                  stance: "supporting",
                  superseded: false,
                });
                content = segs.map((seg, i) =>
                  seg.highlighted ? (
                    <mark key={i} className="demo-hl-span">
                      {seg.text}
                    </mark>
                  ) : (
                    <span key={i}>{seg.text}</span>
                  ),
                );
              } else if (isSupersededMsg && activeSignal.supersededQuote) {
                const segs = segmentTextWithEvidence(msg.text, msg.id, {
                  msg_id: msg.id,
                  speaker: msg.sender,
                  exact_quote: activeSignal.supersededQuote,
                  referenced_field: activeSignal.id,
                  stance: "contradicting",
                  superseded: true,
                });
                content = segs.map((seg, i) =>
                  seg.highlighted ? (
                    <span key={i} className="demo-hl-span contra" title="Superseded earlier time preference">
                      {seg.text}
                    </span>
                  ) : (
                    <span key={i}>{seg.text}</span>
                  ),
                );
              }

              return (
                <div
                  key={msg.id}
                  className={`demo-bubble ${msg.sender === "dealer" ? "dealer" : ""} ${isTargetMsg ? "highlighted" : ""}`}
                >
                  <div className="demo-bubble-meta">
                    <span>
                      <strong>{msg.sender === "customer" ? "Customer" : "Dealer Advisor"}</strong> · {msg.channel} (
                      {msg.type})
                    </span>
                    <span className="mono">{msg.ts}</span>
                  </div>
                  <div style={{ fontSize: 13.5, lineHeight: 1.5 }}>{content}</div>
                </div>
              );
            })}
          </div>

          <div>
            <div className="signal-lens-buttons" role="tablist" aria-label="Inspectable conversation signals">
              {INTERACTIVE_SIGNAL_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  role="tab"
                  aria-selected={opt.id === activeSignal.id}
                  className={`signal-tab-btn ${opt.id === activeSignal.id ? "active" : ""}`}
                  onClick={() => setActiveSignalId(opt.id)}
                >
                  <div style={{ fontSize: 12.5, fontWeight: 700 }}>{opt.label}</div>
                  <div style={{ fontSize: 11.5, color: "var(--ink-secondary)", marginTop: 2 }}>{opt.tag}</div>
                </button>
              ))}
            </div>

            <div className="lens-detail-card">
              <div style={{ fontSize: 12, fontFamily: "var(--font-mono)", color: "var(--brand-terracotta)" }}>
                EVIDENCE ATTRIBUTION · MSG {activeSignal.msgId.toUpperCase()}
              </div>
              <h3 style={{ margin: "6px 0 8px", fontSize: 17 }}>{activeSignal.label}</h3>
              <p style={{ margin: "0 0 12px", fontSize: 13.5, color: "var(--ink-secondary)" }}>
                {activeSignal.explanation}
              </p>

              <div
                style={{
                  padding: "10px 12px",
                  borderRadius: 6,
                  background: "var(--bg-subtle)",
                  border: "1px solid var(--border-stone)",
                  fontSize: 13,
                }}
              >
                <strong>Recommended Advisor Next Step:</strong>
                <div style={{ marginTop: 4 }}>{activeSignal.advisorNextStep}</div>
              </div>

              <div style={{ marginTop: 12, fontSize: 12, color: "var(--ink-secondary)" }}>
                {activeSignal.statusNote}
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

export function IndiaLanguagesSection() {
  const [activeLangId, setActiveLangId] = useState(INDIA_LANGUAGE_EXAMPLES[0].id);
  const current = INDIA_LANGUAGE_EXAMPLES.find((e) => e.id === activeLangId) ?? INDIA_LANGUAGE_EXAMPLES[0];

  return (
    <section id="languages" className="l-section">
      <div className="landing-container">
        <span className="l-eyebrow">Multilingual Reality</span>
        <h2 className="l-h2">Built for how India speaks</h2>
        <p className="l-lead">
          Real dealership WhatsApp and SMS threads mix English, Hinglish, Devanagari, spoken vehicle numbers, and
          mid-thread appointment changes.
        </p>

        <div className="lang-pill-bar" role="tablist" aria-label="Supported conversation patterns">
          {INDIA_LANGUAGE_EXAMPLES.map((ex) => (
            <button
              key={ex.id}
              type="button"
              role="tab"
              aria-selected={ex.id === current.id}
              className={`lang-pill ${ex.id === current.id ? "active" : ""}`}
              onClick={() => setActiveLangId(ex.id)}
            >
              {ex.label}
            </button>
          ))}
        </div>

        <div className="lang-showcase-card">
          <div>
            <div style={{ fontSize: 11.5, fontFamily: "var(--font-mono)", color: "var(--ink-tertiary)" }}>
              INPUT MESSAGE · {current.channel.toUpperCase()}
            </div>
            <blockquote
              style={{
                margin: "10px 0 0",
                padding: "14px 16px",
                background: "var(--bg-subtle)",
                borderLeft: "3px solid var(--brand-terracotta)",
                borderRadius: 4,
                fontSize: 15,
                lineHeight: 1.55,
              }}
            >
              {current.rawText}
            </blockquote>
            {current.transcriptNote && (
              <div
                style={{
                  marginTop: 10,
                  fontSize: 12.5,
                  color: "var(--status-waiting)",
                  background: "var(--status-waiting-bg)",
                  border: "1px solid var(--status-waiting-border)",
                  padding: "8px 10px",
                  borderRadius: 5,
                }}
              >
                {current.transcriptNote}
              </div>
            )}
          </div>

          <div>
            <div style={{ fontSize: 11.5, fontFamily: "var(--font-mono)", color: "var(--ink-tertiary)" }}>
              WHAT REVORA EXTRACTS &amp; VERIFIES
            </div>
            <ul style={{ margin: "10px 0 0 18px", padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
              {current.understoodAs.map((point) => (
                <li key={point} style={{ fontSize: 13.5 }}>
                  {point}
                </li>
              ))}
            </ul>
            <div
              style={{
                marginTop: 14,
                paddingTop: 10,
                borderTop: "1px solid var(--border-stone)",
                fontSize: 12.5,
                color: "var(--ink-secondary)",
                display: "flex",
                alignItems: "center",
                gap: 6,
              }}
            >
              <CheckCircle2 size={14} color="#1F7A4C" aria-hidden="true" />
              <span>{current.deterministicCheck}</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

export function ServiceDeskShowcase({ onOpenApp }: { onOpenApp: () => void }) {
  const [activeTabId, setActiveTabId] = useState(DESK_FEATURE_TABS[0].id);
  const current = DESK_FEATURE_TABS.find((t) => t.id === activeTabId) ?? DESK_FEATURE_TABS[0];

  return (
    <section id="service-desk" className="l-section">
      <div className="landing-container">
        <span className="l-eyebrow">Implemented Advisor Workspace (/app)</span>
        <h2 className="l-h2">The real service desk</h2>
        <p className="l-lead">
          Built around a 1366&times;768 laptop shift workflow — action-first inbox, Evidence Lens, slot recovery, human
          handover, Opportunity Radar, and Safe Mode.
        </p>

        <div className="desk-tabs" role="tablist" aria-label="Cockpit screens">
          {DESK_FEATURE_TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={t.id === current.id}
              className={`lang-pill ${t.id === current.id ? "active" : ""}`}
              onClick={() => setActiveTabId(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="desk-frame">
          <div className="desk-frame-sidebar">
            <div>
              <span className="l-eyebrow">Actual Cockpit View</span>
              <h3 style={{ margin: "4px 0 8px", fontSize: 19 }}>{current.title}</h3>
              <p style={{ margin: 0, fontSize: 13.5, color: "var(--ink-secondary)" }}>{current.summary}</p>
              <div
                style={{
                  marginTop: 14,
                  padding: "10px 12px",
                  borderRadius: 6,
                  border: "1px solid var(--border-stone)",
                  background: "var(--bg-surface)",
                  fontSize: 13,
                }}
              >
                <strong>Advisor Benefit:</strong>
                <div style={{ marginTop: 4, color: "var(--ink-secondary)" }}>{current.advisorValue}</div>
              </div>
              <div style={{ marginTop: 12, display: "flex", flexWrap: "wrap", gap: 6 }} aria-label="Cockpit capabilities">
                {["Action Inbox", "Evidence Lens", "Slot Recovery", "Human Handover", "Opportunity Radar", "Safe Mode"].map(
                  (cap) => (
                    <span key={cap} className="badge" style={{ fontSize: 11 }}>
                      {cap}
                    </span>
                  ),
                )}
              </div>
            </div>

            <button type="button" className="l-btn l-btn-primary" onClick={onOpenApp}>
              Open Live Cockpit <ArrowRight size={15} aria-hidden="true" />
            </button>
          </div>

          <div className="desk-screenshot-wrap">
            <img src={current.screenshot} alt={current.alt} />
          </div>
        </div>
      </div>
    </section>
  );
}

export function ReliabilityProofSection() {
  const [selectedId, setSelectedId] = useState(RELIABILITY_SCENARIOS[0].id);
  const current = RELIABILITY_SCENARIOS.find((r) => r.id === selectedId) ?? RELIABILITY_SCENARIOS[0];

  return (
    <section id="reliability" className="l-section-dark">
      <div className="landing-container">
        <span className="l-eyebrow" style={{ color: "#F28B66" }}>
          ActionGuard &amp; Deterministic Safety
        </span>
        <h2 className="l-h2" style={{ color: "#F6F4EF" }}>
          Reliable by design — never silent with side effects
        </h2>
        <p className="l-lead">
          The language model proposes meaning; deterministic Python owns every database lookup, slot check, retry
          payload, and ticket creation.
        </p>

        <div className="reliability-grid">
          <div className="reliability-menu" role="tablist" aria-label="Reliability guarantees">
            {RELIABILITY_SCENARIOS.map((item) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={item.id === current.id}
                className={`reliability-item ${item.id === current.id ? "active" : ""}`}
                onClick={() => setSelectedId(item.id)}
              >
                {item.title}
              </button>
            ))}
          </div>

          <div className="reliability-detail">
            <div style={{ fontSize: 12, fontFamily: "var(--font-mono)", color: "#F28B66" }}>{current.guarantee}</div>
            <h3 style={{ margin: "6px 0 0", fontSize: 20, color: "#FFFFFF" }}>{current.title}</h3>

            <div className="reliability-flow">
              {current.steps.map((s) => (
                <div key={s.stage} className="reliability-step">
                  <div style={{ fontWeight: 700, color: "#FFFFFF", marginBottom: 4 }}>{s.stage}</div>
                  <div style={{ color: "#C4CBD4" }}>{s.detail}</div>
                </div>
              ))}
            </div>

            <div
              style={{
                marginTop: 14,
                paddingTop: 12,
                borderTop: "1px solid #2D3542",
                fontSize: 12.5,
                color: "#9AA4B2",
                display: "flex",
                gap: 8,
                alignItems: "center",
              }}
            >
              <ShieldAlert size={14} color="#F28B66" aria-hidden="true" />
              <span>Operational limit: {current.honestyLimit}</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

export function OpportunityRadarSection() {
  return (
    <section id="opportunity-radar" className="l-section">
      <div className="landing-container">
        <span className="l-eyebrow">Opportunity Radar</span>
        <h2 className="l-h2">Spot genuine buyers without ignoring urgent service</h2>
        <p className="l-lead">
          Service conversations frequently hide new-car, exchange, accessory, and extended-warranty leads — separated
          strictly from customer complaints and urgent safety queues.
        </p>

        <div className="radar-split-grid">
          <div className="radar-col">
            <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--status-sales)" }}>
              <TrendingUp size={18} aria-hidden="true" />
              <strong>Captured Sales Opportunities (Customer-Authored)</strong>
            </div>

            <div className="radar-example">
              <span className="badge sales">Exchange Lead</span>
              <div style={{ marginTop: 6, fontSize: 13.5 }}>
                &ldquo;Purani Dzire exchange karke nayi Brezza lene ka plan hai, kitna value milega?&rdquo;
              </div>
              <div style={{ marginTop: 4, fontSize: 12, color: "var(--ink-secondary)" }}>
                Quotes exact customer text and queues a Sales Desk handover separately from service status.
              </div>
            </div>

            <div className="radar-example">
              <span className="badge sales">Accessories / Extended Warranty</span>
              <div style={{ marginTop: 6, fontSize: 13.5 }}>
                &ldquo;Service ke saath Punch ke liye alloy wheels aur reverse camera ka rate bhej dena.&rdquo;
              </div>
              <div style={{ marginTop: 4, fontSize: 12, color: "var(--ink-secondary)" }}>
                Accessory request stays linked to the service booking so nothing falls between desks.
              </div>
            </div>
          </div>

          <div className="radar-col">
            <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--status-urgent)" }}>
              <AlertTriangle size={18} aria-hidden="true" />
              <strong>Noise Filtered &amp; Safety Precedence Enforced</strong>
            </div>

            <div className="radar-example">
              <span className="badge">Decoy Ignored · Dealer Offer / Negation</span>
              <div style={{ marginTop: 6, fontSize: 13.5 }}>
                Dealer: &ldquo;Sir extended warranty 20% off chal rahi hai.&rdquo; &rarr; Customer: &ldquo;Nahi abhi
                nahi chahiye.&rdquo;
              </div>
              <div style={{ marginTop: 4, fontSize: 12, color: "var(--ink-secondary)" }}>
                Dealer pitches, rejected add-ons, and third-party remarks are rejected — zero phantom CRM leads.
              </div>
            </div>

            <div className="radar-example" style={{ borderColor: "var(--status-urgent-border)", background: "var(--status-urgent-bg)" }}>
              <span className="badge urgent">Safety Precedence Over Sales</span>
              <div style={{ marginTop: 6, fontSize: 13.5 }}>
                &ldquo;Brakes fail ho rahe hain! Vaise agle mahine nayi car bhi leni hai.&rdquo;
              </div>
              <div style={{ marginTop: 4, fontSize: 12, color: "var(--status-urgent)" }}>
                Urgent safety handover executes FIRST; the sales opportunity remains tagged without interrupting safety triage.
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

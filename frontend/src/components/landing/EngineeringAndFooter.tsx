import { ArrowRight, ChevronDown } from "lucide-react";

export function EngineeringCredibilitySection() {
  return (
    <section id="engineering" className="l-section" style={{ background: "var(--bg-subtle)" }}>
      <div className="landing-container">
        <span className="l-eyebrow">Architecture &amp; Model Selection</span>
        <h2 className="l-h2">Engineering credibility</h2>
        <p className="l-lead">
          Every architectural choice in Revora was decided through measured experiments on the development benchmark —
          rejecting unnecessary complexity whenever simpler extraction proved stronger.
        </p>

        <details className="credibility-details">
          <summary>
            <span>Inspect measured design trade-offs (model choice, extraction shape, and Flight Recorder)</span>
            <ChevronDown size={16} aria-hidden="true" />
          </summary>

          <div className="credibility-body">
            <div className="credibility-card">
              <strong>1. Why Gemini 3.5 Flash-Lite + Compact Direct Extraction</strong>
              <p style={{ margin: "6px 0 0", color: "var(--ink-secondary)" }}>
                A nested event-sourcing schema (<code>threadsense_v1</code>) added +56% completion tokens and dropped
                exact quote validity from <code>1.000</code> to <code>0.833</code> on Stage A screening. Compact direct
                extraction (<code>direct_v3_compact</code>) with conversation-only prompting achieved{" "}
                <strong>0.983 intent macro-F1</strong> and <strong>1.000 booking/escalation</strong> on our 36-thread{" "}
                <code>DEV_TUNE</code> benchmark (1,058.9 avg tokens; 1.278 avg calls).
              </p>
              <p style={{ margin: "6px 0 0", fontSize: 12, color: "var(--ink-tertiary)" }}>
                Disclosure: the numbers above describe a historical development experiment. The current release
                uses compact extraction with independent booking authorization. Final reports identify the exact
                tested source and prompt; repeated labelled evaluations are not independent holdouts.
              </p>
            </div>

            <div className="credibility-card">
              <strong>2. Why Deterministic Python Owns Side Effects</strong>
              <p style={{ margin: "6px 0 0", color: "var(--ink-secondary)" }}>
                The model emits typed semantic proposals only. Python resolves relative dates strictly against{" "}
                <code>thread.now</code>, requires positive customer authorization for the date and time, assigns one
                deterministic idempotency key per logical thread, handles 503 retries and 409 slot-full fallbacks, and
                triggers Safe Mode without silent hallucinations when daily quota exhausts.
              </p>
            </div>

            <div className="credibility-card">
              <strong>3. Flight Recorder Execution Receipts</strong>
              <p style={{ margin: "6px 0 0", color: "var(--ink-secondary)" }}>
                Every operational decision links to actual pipeline events (lookup outcomes, spoken-plate candidates,
                evidence checks, tool retries, commit receipts) rather than post-hoc generated summaries.
              </p>
            </div>

            <div className="credibility-card">
              <strong>4. Public Demo Session &amp; Quota Isolation</strong>
              <p style={{ margin: "6px 0 0", color: "var(--ink-secondary)" }}>
                Visitor mutations use copy-on-write per-session cookies so shared demonstration records remain intact
                and isolated. Public simulator calls enforce server-side global RPM, per-session hourly limits, and
                concurrency guards plus a persistent provider-attempt budget. Public processing and advisor records
                require authentication; the local grading configuration retains unrestricted evaluator access.
              </p>
            </div>
          </div>
        </details>
      </div>
    </section>
  );
}

export function LandingFooter({ onOpenApp }: { onOpenApp: () => void }) {
  return (
    <>
      <section className="final-cta-section">
        <div className="landing-container" style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 20 }}>
          <div>
            <span className="l-eyebrow">Ready on Laptop &amp; Mobile</span>
            <h2 className="l-h2">Give every conversation a next step.</h2>
            <p className="l-lead" style={{ marginTop: 10 }}>
              Open the interactive Service Advisor Cockpit to triage urgent repairs, recover unavailable slots, and
              route verified vehicle buyers.
            </p>
          </div>
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
            <button type="button" className="l-btn l-btn-primary" onClick={onOpenApp}>
              Open Service Desk <ArrowRight size={16} aria-hidden="true" />
            </button>
            <a href="#live-demo" className="l-btn">
              Try Live Demo
            </a>
          </div>
        </div>
      </section>

      <footer className="landing-footer">
        <div className="landing-container" style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
          <div>
            <strong>REVORA</strong> · Automotive Service Intelligence · Built for Indian Dealership Teams (Synthetic
            reference data: Sharma Motors Service)
          </div>
          <div style={{ display: "flex", gap: 16 }}>
            <a href="#top" style={{ color: "inherit" }}>
              Back to top
            </a>
            <a
              href="/app"
              style={{ color: "inherit" }}
              onClick={(e) => {
                e.preventDefault();
                onOpenApp();
              }}
            >
              Service Desk (/app)
            </a>
          </div>
        </div>
      </footer>
    </>
  );
}

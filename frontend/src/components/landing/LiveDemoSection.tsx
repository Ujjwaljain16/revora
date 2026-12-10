import { AlertTriangle, ArrowRight, Play, ShieldAlert, TrendingUp } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cockpitClient } from "../../api/cockpitClient";
import type { CockpitMeta, CockpitThreadRecord, EvidenceItem } from "../../types/cockpit";
import {
  escalationReasonLabel,
  formatSlotDate,
  intentLabel,
  issueLabel,
  segmentTextWithEvidence,
  windowLabel,
} from "../../utils/formatters";
import { CURATED_DEMO_PRESETS } from "./LandingData";

function bookingStatusLabel(status: string): string {
  if (status === "booked") return "Confirmed Booking";
  if (status === "awaiting_customer") return "Waiting for Customer Choice";
  return "No Bay Booking Needed";
}

interface LiveDemoSectionProps {
  onOpenThreadInApp: (threadId?: string) => void;
}

type DemoTabMode = "saved" | "live";

export function LiveDemoSection({ onOpenThreadInApp }: LiveDemoSectionProps) {
  const [mode, setMode] = useState<DemoTabMode>("saved");
  const [selectedPresetId, setSelectedPresetId] = useState<string>(CURATED_DEMO_PRESETS[0].id);
  const preset = CURATED_DEMO_PRESETS.find((p) => p.id === selectedPresetId) ?? CURATED_DEMO_PRESETS[0];

  const [meta, setMeta] = useState<CockpitMeta | null>(null);
  const [savedRecord, setSavedRecord] = useState<CockpitThreadRecord | null>(null);
  const [savedLoading, setSavedLoading] = useState<boolean>(false);
  const [savedError, setSavedError] = useState<string | null>(null);

  // Live pipeline state (completely separate from saved demo cache)
  const [livePhone, setLivePhone] = useState<string>(preset.simPhone);
  const [liveChannel, setLiveChannel] = useState<"whatsapp" | "sms">(preset.simChannel);
  const [liveType, setLiveType] = useState<"text" | "voice_note_transcript" | "forwarded">(preset.simType);
  const [liveNow, setLiveNow] = useState<string>(preset.simNow);
  const [liveText, setLiveText] = useState<string>(preset.simText);
  const [liveSubmitting, setLiveSubmitting] = useState<boolean>(false);
  const [liveRecord, setLiveRecord] = useState<CockpitThreadRecord | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const liveGeneration = useRef(0);
  useEffect(() => {
    ++liveGeneration.current;
    setLiveRecord(null);
    setLiveSubmitting(false);
    return () => { ++liveGeneration.current; };
  }, [mode, selectedPresetId]);

  useEffect(() => {
    cockpitClient.getMeta().then(setMeta).catch(() => null);
  }, []);

  // Load verified saved demo snapshot on demand (0 model quota used)
  useEffect(() => {
    if (mode !== "saved") return;
    let cancelled = false;
    setSavedLoading(true);
    setSavedError(null);
    cockpitClient
      .getThread(preset.threadId)
      .then((rec) => {
        if (!cancelled) setSavedRecord(rec);
      })
      .catch((err) => {
        if (!cancelled) setSavedError(err instanceof Error ? err.message : "Could not load saved demonstration.");
      })
      .finally(() => {
        if (!cancelled) setSavedLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [mode, preset.threadId]);

  function handleSelectPreset(nextId: string) {
    const next = CURATED_DEMO_PRESETS.find((p) => p.id === nextId);
    if (!next) return;
    setSelectedPresetId(next.id);
    setLivePhone(next.simPhone);
    setLiveChannel(next.simChannel);
    setLiveType(next.simType);
    setLiveNow(next.simNow);
    setLiveText(next.simText);
    setLiveError(null);
  }

  async function handleRunLive(e: React.FormEvent) {
    e.preventDefault();
    if (!liveText.trim() || liveSubmitting) return;
    setLiveSubmitting(true);
    const generation = ++liveGeneration.current;
    setLiveError(null);
    setLiveRecord(null);
    try {
      const rec = await cockpitClient.simulateThread({
        scenario_id: preset.simScenarioId,
        now: liveNow,
        messages: [
          {
            sender: "customer",
            channel: liveChannel,
            type: liveType,
            phone: livePhone,
            text: liveText.trim(),
          },
        ],
      });
      if (generation !== liveGeneration.current) return;
      setLiveRecord(rec);
      cockpitClient.getMeta().then(setMeta).catch(() => null);
    } catch (err) {
      if (generation === liveGeneration.current) setLiveError(err instanceof Error ? err.message : "Live processing failed.");
    } finally {
      if (generation === liveGeneration.current) setLiveSubmitting(false);
    }
  }

  const activeRecord = mode === "saved" ? savedRecord : liveRecord;
  const activeSnapshot = activeRecord?.snapshot;
  const ticket = activeSnapshot?.official_ticket;
  const isSafeMode = Boolean(activeSnapshot?.safe_mode.active);

  const primaryEvidenceItem: EvidenceItem | null = activeSnapshot
    ? activeSnapshot.supporting_evidence.find((ev) => ev.msg_id && ev.exact_quote) ??
      (ticket?.sales_lead.evidence[0]
        ? {
            msg_id: activeSnapshot.messages.find((m) => m.sender === "customer" && m.text.includes(ticket.sales_lead.evidence[0]))?.id ?? null,
            speaker: "customer",
            exact_quote: ticket.sales_lead.evidence[0],
            referenced_field: "sales_lead",
            stance: "supporting",
            superseded: false,
          }
        : null)
    : null;

  function renderStatusBadge() {
    if (mode === "saved") {
      return (
        <span className="badge" data-testid="demo-mode-badge">
          Saved Demonstration · Verified Archive ({preset.threadId})
        </span>
      );
    }
    if (liveSubmitting) {
      return (
        <span className="badge waiting" data-testid="demo-mode-badge">
          Live Processing...
        </span>
      );
    }
    if (liveError) {
      return (
        <span className="badge urgent" data-testid="demo-mode-badge">
          Processing Failed
        </span>
      );
    }
    if (liveRecord && isSafeMode) {
      return (
        <span className="badge waiting" data-testid="demo-mode-badge">
          Safe Mode Active (Fallback Run)
        </span>
      );
    }
    if (liveRecord) {
      return (
        <span className="badge confirmed" data-testid="demo-mode-badge">
          Live Pipeline Output
        </span>
      );
    }
    return (
      <span className="badge" data-testid="demo-mode-badge">
        Ready for Live Run
      </span>
    );
  }

  return (
    <section id="live-demo" className="l-section">
      <div className="landing-container">
        <span className="l-eyebrow">Interactive Product Trial</span>
        <h2 className="l-h2">Test Revora Live</h2>
        <p className="l-lead">
          Inspect real saved workshop runs immediately with zero model quota, or switch to{" "}
          <strong>Live Pipeline</strong> to send custom English, Hinglish, or Hindi text through the guarded backend.
        </p>

        <div className="live-demo-shell">
          <div className="live-mode-bar">
            <div className="mode-switch-group" role="tablist" aria-label="Demo execution mode">
              <button
                type="button"
                role="tab"
                aria-selected={mode === "saved"}
                className={`mode-switch-btn ${mode === "saved" ? "active" : ""}`}
                onClick={() => setMode("saved")}
              >
                Saved Demonstration (0 Quota)
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === "live"}
                className={`mode-switch-btn ${mode === "live" ? "active" : ""}`}
                onClick={() => setMode("live")}
              >
                Run Live Pipeline
              </button>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              {renderStatusBadge()}
              {meta?.quota_breaker_open && (
                <span className="badge waiting" title={meta.quota_breaker_reason ?? "Daily quota reached"}>
                  Model Quota Guard Open &rarr; Safe Mode Ready
                </span>
              )}
            </div>
          </div>

          <div className="live-demo-body">
            {/* Left column: Scenarios & Editor */}
            <div className="live-input-panel">
              <div style={{ fontSize: 12, fontFamily: "var(--font-mono)", color: "var(--ink-tertiary)" }}>
                CURATED WORKSHOP SCENARIOS
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {CURATED_DEMO_PRESETS.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`signal-tab-btn ${item.id === preset.id ? "active" : ""}`}
                    onClick={() => handleSelectPreset(item.id)}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "center" }}>
                      <strong style={{ fontSize: 13 }}>{item.title}</strong>
                      <span className="mono" style={{ fontSize: 11, color: "var(--ink-secondary)" }}>
                        {item.shortTag}
                      </span>
                    </div>
                    <div style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 4 }}>
                      {item.description}
                    </div>
                  </button>
                ))}
              </div>

              {mode === "live" && (
                <form onSubmit={handleRunLive} style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 6 }}>
                  <p style={{ margin: 0, fontSize: 13, color: "var(--text-muted)" }}>Use mock details only. Do not enter real personal or financial information. Live runs share workshop capacity.</p>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                    <label style={{ fontSize: 12 }}>
                      Channel
                      <select
                        value={liveChannel}
                        onChange={(e) => setLiveChannel(e.target.value as "whatsapp" | "sms")}
                        style={{
                          width: "100%",
                          marginTop: 4,
                          padding: "6px 8px",
                          borderRadius: 5,
                          border: "1px solid var(--border-strong)",
                        }}
                      >
                        <option value="whatsapp">WhatsApp</option>
                        <option value="sms">SMS</option>
                      </select>
                    </label>
                    <label style={{ fontSize: 12 }}>
                      Message Format
                      <select
                        value={liveType}
                        onChange={(e) =>
                          setLiveType(e.target.value as "text" | "voice_note_transcript" | "forwarded")
                        }
                        style={{
                          width: "100%",
                          marginTop: 4,
                          padding: "6px 8px",
                          borderRadius: 5,
                          border: "1px solid var(--border-strong)",
                        }}
                      >
                        <option value="text">Text</option>
                        <option value="voice_note_transcript">Voice-Note Transcript</option>
                        <option value="forwarded">Forwarded Text</option>
                      </select>
                    </label>
                  </div>

                  <label style={{ fontSize: 12 }}>
                    Customer Message (English, Hinglish, or Hindi Devanagari)
                    <textarea
                      rows={4}
                      maxLength={2000}
                      value={liveText}
                      onChange={(e) => setLiveText(e.target.value)}
                      style={{
                        width: "100%",
                        marginTop: 4,
                        padding: 10,
                        borderRadius: 6,
                        border: "1px solid var(--border-strong)",
                        resize: "vertical",
                      }}
                    />
                  </label>

                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
                    <span style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                      Isolated visitor session · Server rate-protected
                    </span>
                    <button
                      type="submit"
                      className="l-btn l-btn-primary l-btn-sm"
                      disabled={liveSubmitting || !liveText.trim()}
                    >
                      <Play size={13} aria-hidden="true" />
                      {liveSubmitting ? "Running Pipeline..." : "Run Live Pipeline"}
                    </button>
                  </div>
                </form>
              )}
            </div>

            {/* Right column: Honest Decision Card */}
            <div className="live-output-panel">
              {mode === "saved" && savedLoading && (
                <div style={{ fontSize: 13.5, color: "var(--ink-secondary)" }}>
                  Loading archived demonstration record {preset.threadId}...
                </div>
              )}

              {mode === "saved" && savedError && (
                <div className="banner safemode" role="alert">
                  <span>{savedError}</span>
                </div>
              )}

              {mode === "live" && liveSubmitting && (
                <div style={{ fontSize: 13.5, color: "var(--ink-secondary)" }}>
                  Running semantic extraction, ActionGuard policy checks, and mock tool booking in your isolated visitor
                  session...
                </div>
              )}

              {mode === "live" && liveError && (
                <div className="banner urgent" role="alert" style={{ flexDirection: "column", alignItems: "flex-start" }}>
                  <strong>Processing failed</strong>
                  <span style={{ fontSize: 13 }}>{liveError}</span>
                </div>
              )}

              {mode === "live" && !liveSubmitting && !liveError && !liveRecord && (
                <div style={{ fontSize: 13.5, color: "var(--ink-secondary)" }}>
                  Select a scenario or edit the customer message on the left, then click{" "}
                  <strong>Run Live Pipeline</strong> to process it through Revora&apos;s backend.
                </div>
              )}

              {activeSnapshot && ticket && (
                <>
                  {isSafeMode && (
                    <div className="banner safemode" role="status">
                      <div>
                        <strong>Revora Safe Mode Active:</strong> Automatic understanding was unavailable or throttled (
                        <span className="mono">{activeSnapshot.safe_mode.reason ?? "fallback"}</span>). Deterministic
                        lookup and risk signals remained active.
                      </div>
                    </div>
                  )}

                  {ticket.injection_detected && (
                    <div className="banner security" role="note">
                      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        <ShieldAlert size={14} aria-hidden="true" />
                        <span>
                          <strong>Security Note:</strong> Embedded instruction flagged &amp; quarantined; legitimate
                          service request preserved.
                        </span>
                      </div>
                    </div>
                  )}

                  {mode === "saved" && (
                    <div style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                      Historical sample (<span className="mono">{ticket.thread_id}</span>) — archived ticket/slot IDs
                      shown for illustration and may not reside on the current mock server.
                    </div>
                  )}

                  <div className="live-summary-grid">
                    <div className="panel" style={{ padding: 10 }}>
                      <div style={{ fontSize: 11, color: "var(--ink-tertiary)", textTransform: "uppercase" }}>
                        Customer &amp; Request
                      </div>
                      <div style={{ fontWeight: 600, marginTop: 3 }}>
                        {activeSnapshot.customer.display_name || "Unregistered / Pending Verification"}
                      </div>
                      <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", marginTop: 2 }}>
                        {intentLabel(ticket.intent)} · {issueLabel(ticket.issue_category)}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 2 }}>
                        Vehicle: {ticket.vehicle.model ?? "Not identified"}{" "}
                        {ticket.vehicle.reg_number ? `(${ticket.vehicle.reg_number})` : ""}
                      </div>
                    </div>

                    <div className="panel" style={{ padding: 10 }}>
                      <div style={{ fontSize: 11, color: "var(--ink-tertiary)", textTransform: "uppercase" }}>
                        Slot &amp; Booking Status
                      </div>
                      <div style={{ fontWeight: 600, marginTop: 3 }}>{bookingStatusLabel(ticket.booking.status)}</div>
                      <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", marginTop: 2 }}>
                        {activeSnapshot.booking_outcome.requested_date
                          ? `${formatSlotDate(activeSnapshot.booking_outcome.requested_date)} · ${windowLabel(activeSnapshot.booking_outcome.requested_window)}`
                          : "No specific slot requested"}
                      </div>
                      <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-tertiary)", marginTop: 2 }}>
                        Ticket: {ticket.booking.ticket_id ?? "Pending"}
                        {ticket.booking.slot_id ? ` · Slot ${ticket.booking.slot_id}` : ""}
                      </div>
                    </div>
                  </div>

                  {ticket.escalation.escalate && (
                    <div
                      style={{
                        padding: "8px 10px",
                        borderRadius: 6,
                        background: "var(--status-urgent-bg)",
                        border: "1px solid var(--status-urgent-border)",
                        fontSize: 12.5,
                        color: "var(--status-urgent)",
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                      }}
                    >
                      <AlertTriangle size={14} aria-hidden="true" />
                      <span>
                        <strong>Escalation:</strong> {escalationReasonLabel(ticket.escalation.reason)}
                      </span>
                    </div>
                  )}

                  {ticket.sales_lead.is_lead && (
                    <div
                      style={{
                        padding: "8px 10px",
                        borderRadius: 6,
                        background: "var(--status-sales-bg)",
                        border: "1px solid var(--status-sales-border)",
                        fontSize: 12.5,
                        color: "var(--status-sales)",
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                      }}
                    >
                      <TrendingUp size={14} aria-hidden="true" />
                      <span>
                        <strong>Sales Opportunity ({ticket.sales_lead.interest}):</strong>{" "}
                        {ticket.sales_lead.evidence[0] ?? "Detected in customer text"}
                      </span>
                    </div>
                  )}

                  <div className="panel" style={{ padding: 10 }}>
                    <div style={{ fontSize: 11, color: "var(--ink-tertiary)", textTransform: "uppercase", marginBottom: 6 }}>
                      Messages &amp; Highlighted Evidence
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                      {activeSnapshot.messages.map((m) => {
                        const segs =
                          m.sender === "customer" && primaryEvidenceItem
                            ? segmentTextWithEvidence(m.text, m.id, primaryEvidenceItem)
                            : [{ text: m.text, highlighted: false, contradicting: false }];
                        return (
                          <div
                            key={m.id}
                            style={{
                              fontSize: 12.5,
                              padding: "6px 8px",
                              borderRadius: 5,
                              background: m.sender === "customer" ? "var(--bg-subtle)" : "var(--bg-muted)",
                              border: "1px solid var(--border-stone)",
                            }}
                          >
                            <span style={{ fontWeight: 600, fontSize: 11, color: "var(--ink-secondary)" }}>
                              {m.sender === "customer" ? "Customer" : "Dealer"} ({m.type === "voice_note_transcript" ? "Voice Transcript" : m.channel}
                              ):{" "}
                            </span>
                            {segs.map((s, idx) =>
                              s.highlighted ? (
                                <mark key={idx} className="demo-hl-span">
                                  {s.text}
                                </mark>
                              ) : (
                                <span key={idx}>{s.text}</span>
                              ),
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>

                  <div
                    style={{
                      padding: "10px 12px",
                      borderRadius: 6,
                      border: "1px solid var(--border-strong)",
                      background: "var(--bg-surface)",
                      fontSize: 13,
                    }}
                  >
                    <strong>Recommended Next Action:</strong> {activeSnapshot.recommended_action_summary}
                  </div>

                  <details style={{ fontSize: 12 }}>
                    <summary style={{ cursor: "pointer", fontWeight: 600, color: "var(--ink-secondary)" }}>
                      Execution Inspector ({activeSnapshot.flight_recorder_events.length} recorded events)
                    </summary>
                    <div
                      className="mono"
                      style={{
                        marginTop: 8,
                        padding: 10,
                        borderRadius: 6,
                        background: "var(--bg-surface)",
                        border: "1px solid var(--border-stone)",
                        fontSize: 11.5,
                      }}
                    >
                      <div>
                        Origin: {activeRecord?.source_kind} · Model: {activeRecord?.model_id ?? "N/A"} · Prompt:{" "}
                        {activeRecord?.prompt_version ?? "N/A"}
                      </div>
                      <div>
                        Usage: {ticket.usage.llm_calls} LLM call(s) · {ticket.usage.prompt_tokens} prompt /{" "}
                        {ticket.usage.completion_tokens} completion tokens
                      </div>
                      {activeSnapshot.flight_recorder_events.length === 0 ? (
                        <div style={{ marginTop: 6, color: "var(--ink-secondary)" }}>
                          No live Flight Recorder events archived for this historical sample.
                        </div>
                      ) : (
                        <ul style={{ margin: "6px 0 0 16px", padding: 0 }}>
                          {activeSnapshot.flight_recorder_events.slice(0, 6).map((ev, i) => (
                            <li key={i}>
                              {ev.elapsed_ms}ms · {ev.event_type} ({ev.outcome})
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </details>

                  <div style={{ display: "flex", justifyContent: "flex-end" }}>
                    <button
                      type="button"
                      className="l-btn l-btn-dark l-btn-sm"
                      onClick={() => onOpenThreadInApp(ticket.thread_id)}
                    >
                      Open in /app Cockpit <ArrowRight size={14} aria-hidden="true" />
                    </button>
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

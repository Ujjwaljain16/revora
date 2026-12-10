import { AlertTriangle, Mic, ShieldAlert } from "lucide-react";
import { useEffect, useRef } from "react";
import type { CockpitThreadRecord, EvidenceItem } from "../types/cockpit";
import {
  escalationReasonLabel,
  formatDemoTimestamp,
  formatSlotDate,
  intentLabel,
  issueLabel,
  segmentTextWithEvidence,
  windowLabel,
} from "../utils/formatters";

interface Props {
  record: CockpitThreadRecord;
  activeEvidence: EvidenceItem | null;
  onSelectEvidence: (ev: EvidenceItem | null) => void;
  onOpenInspector: () => void;
}

const EVIDENCE_LABEL: Record<string, string> = {
  escalation: "Escalation Signal",
  requested_slot: "Appointment Request",
  sales_lead: "Sales Opportunity",
  injection_detected: "Security Note",
  booking: "Booking Guard",
};

export function EvidenceLensThread({ record, activeEvidence, onSelectEvidence, onOpenInspector }: Props) {
  const { snapshot } = record;
  const t = snapshot.official_ticket;
  const msgRefs = useRef<Record<string, HTMLDivElement | null>>({});

  useEffect(() => {
    if (activeEvidence?.msg_id) {
      const node = msgRefs.current[activeEvidence.msg_id];
      if (node && typeof node.scrollIntoView === "function") {
        node.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }
  }, [activeEvidence]);

  const allEvidence = [...snapshot.supporting_evidence, ...snapshot.contradicting_evidence];
  const clickableEvidence = allEvidence.filter((e) => Boolean(e.msg_id && e.exact_quote));
  const custPhone = snapshot.messages.find((m) => m.sender === "customer")?.phone ?? "Unknown";

  const requestedSlotText = snapshot.booking_outcome.requested_date
    ? `${formatSlotDate(snapshot.booking_outcome.requested_date)} · ${windowLabel(snapshot.booking_outcome.requested_window)}`
    : "Not requested / incomplete";

  const bookingText =
    t.booking.status === "booked"
      ? `Confirmed (${t.booking.slot_id ?? "Slot OK"})`
      : t.booking.status === "awaiting_customer"
        ? "Waiting on customer choice"
        : "No bay booking needed";

  const isSavedSample = record.source_kind === "saved_benchmark_sample";

  return (
    <>
      {snapshot.safe_mode.active && (
        <div className="banner safemode" role="status">
          <div>
            <strong>Revora Safe Mode:</strong> Automatic understanding is temporarily limited. Revora is preserving requests for advisor review.
            <div style={{ fontSize: 12.5, marginTop: 4 }}>
              Ticket <span className="mono">{t.booking.ticket_id ?? "Pending"}</span> ·{" "}
              {t.escalation.escalate
                ? `Independent safety/legal signal preserved (${escalationReasonLabel(t.escalation.reason)}).`
                : "Verify customer need directly from original messages."}
            </div>
          </div>
          <button type="button" className="btn btn-sm" onClick={onOpenInspector}>
            Technical details
          </button>
        </div>
      )}

      {t.injection_detected && (
        <div className="banner security" role="note">
          <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
            <ShieldAlert size={16} style={{ marginTop: 2, flexShrink: 0 }} aria-hidden="true" />
            <div>
              <strong>Security Note:</strong> Unusual embedded instruction ignored — customer&apos;s authentic request was preserved normally.
            </div>
          </div>
          {clickableEvidence.find((e) => e.referenced_field === "injection_detected") && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() =>
                onSelectEvidence(
                  clickableEvidence.find((e) => e.referenced_field === "injection_detected") ?? null,
                )
              }
            >
              Highlight text
            </button>
          )}
        </div>
      )}

      {/* Header & Verified Customer Metadata */}
      <section className="panel" aria-label="Ticket overview">
        <div className="ticket-header">
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <h2 style={{ margin: 0, fontSize: 18 }}>
                {snapshot.customer.display_name || custPhone}
              </h2>
              <span className="badge mono">{t.thread_id}</span>
              {t.booking.ticket_id && <span className="badge mono">{t.booking.ticket_id}</span>}
              <span
                className="badge"
                title={
                  isSavedSample
                    ? "Historical illustrative demonstration — archived ticket/slot IDs from the benchmark sample run, not necessarily active on the current mock server."
                    : "Data origin: live pipeline execution"
                }
              >
                {isSavedSample ? record.sample_label || "Historical Demo Sample" : "Live Pipeline Run"}
              </span>
            </div>
            <div style={{ marginTop: 6, color: "var(--ink-secondary)", fontSize: 13 }}>
              {snapshot.recommended_action_summary}
            </div>
          </div>

          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            {t.escalation.escalate && (
              <span className="badge urgent">
                <AlertTriangle size={12} aria-hidden="true" />{" "}
                {escalationReasonLabel(t.escalation.reason)}
              </span>
            )}
            <span
              className={`badge ${
                t.urgency === "high" ? "urgent" : t.urgency === "medium" ? "waiting" : ""
              }`}
            >
              {t.urgency.toUpperCase()} URGENCY
            </span>
            <span className="badge">Mood: {t.mood}</span>
          </div>
        </div>

        <div className="customer-meta-grid">
          <div className="meta-cell">
            <label>Customer &amp; Phone</label>
            <div className="val">
              {snapshot.customer.customer_id ? (
                <>
                  <span className="mono">{snapshot.customer.customer_id}</span> ·{" "}
                </>
              ) : (
                "Unverified · "
              )}
              <span className="mono">{custPhone}</span>
            </div>
          </div>
          <div className="meta-cell">
            <label>Vehicle</label>
            <div className="val">
              {snapshot.customer.vehicle_model || "Unknown Model"}
              {snapshot.customer.vehicle_reg_number ? (
                <>
                  {" "}
                  · <span className="mono">{snapshot.customer.vehicle_reg_number}</span>
                </>
              ) : (
                " · Reg unverified"
              )}
            </div>
          </div>
          <div className="meta-cell">
            <label>Service Request</label>
            <div className="val">
              {intentLabel(t.intent)} ({issueLabel(t.issue_category)})
            </div>
          </div>
          <div className="meta-cell">
            <label>Requested Slot &amp; Status</label>
            <div className="val">
              {requestedSlotText}
              <div style={{ fontSize: 12, color: "var(--ink-secondary)", fontWeight: 500 }}>
                {bookingText}
              </div>
            </div>
          </div>
        </div>

        {snapshot.human_review_reasons.length > 0 && (
          <div
            style={{
              marginTop: 10,
              padding: "7px 10px",
              borderRadius: 4,
              background: "var(--bg-subtle)",
              border: "1px solid var(--border-stone)",
              fontSize: 12.5,
              color: "var(--ink-secondary)",
            }}
          >
            <strong>Why review was requested:</strong> {snapshot.human_review_reasons.join(" · ")}
          </div>
        )}
      </section>

      {/* Evidence Lens Strip */}
      <section className="panel" aria-label="Evidence lens">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 8 }}>
          <strong style={{ fontSize: 13 }}>Evidence Lens — Click any pill to highlight source text</strong>
          {activeEvidence && (
            <button type="button" className="btn btn-sm" onClick={() => onSelectEvidence(null)}>
              Clear highlight
            </button>
          )}
        </div>

        {clickableEvidence.length === 0 ? (
          <div style={{ fontSize: 12.5, color: "var(--ink-secondary)" }}>
            No exact text-span provenance recorded for this ticket (decision comes from customer metadata or overall context — never fabricated).
          </div>
        ) : (
          <div className="evidence-strip">
            {clickableEvidence.map((ev, idx) => {
              const isActive =
                activeEvidence?.msg_id === ev.msg_id &&
                activeEvidence?.exact_quote === ev.exact_quote &&
                activeEvidence?.referenced_field === ev.referenced_field;
              const isContra = ev.stance === "contradicting" || ev.superseded;
              return (
                <button
                  key={`${ev.msg_id}-${ev.referenced_field}-${idx}`}
                  type="button"
                  className={`evidence-chip ${isContra ? "contradicting" : "supporting"} ${isActive ? "active" : ""}`}
                  onClick={() => onSelectEvidence(isActive ? null : ev)}
                >
                  <span>{isContra ? "Contradicting:" : "Evidence:"}</span>
                  <strong>{EVIDENCE_LABEL[ev.referenced_field] ?? ev.referenced_field}</strong>
                  <span className="mono" style={{ fontSize: 11, color: "var(--ink-secondary)" }}>
                    ({ev.msg_id})
                  </span>
                </button>
              );
            })}
          </div>
        )}

        {activeEvidence && (
          <div
            style={{
              marginTop: 10,
              padding: "8px 10px",
              borderRadius: 4,
              border: "1px solid var(--border-strong)",
              background: "var(--bg-subtle)",
              fontSize: 12.5,
            }}
          >
            <strong>
              {activeEvidence.stance === "contradicting" ? "Contradicting / Superseded" : "Verified"} (
              {activeEvidence.speaker === "customer" ? "Customer-authored" : "Dealership / Rule"} ·{" "}
              {activeEvidence.msg_id}):
            </strong>{" "}
            &ldquo;{activeEvidence.exact_quote}&rdquo;
            {activeEvidence.rule_id && (
              <span className="mono" style={{ marginLeft: 8, fontSize: 11, color: "var(--ink-secondary)" }}>
                [{activeEvidence.rule_id}]
              </span>
            )}
          </div>
        )}
      </section>

      {/* Observed Slot Mentions (strictly non-fabricated deterministic mentions if present) */}
      {snapshot.observed_slot_mentions.length > 0 && (
        <section className="panel" aria-label="Observed date mentions" style={{ padding: "10px 14px" }}>
          <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-secondary)", marginBottom: 6 }}>
            Observed Date Mentions in Thread
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {snapshot.observed_slot_mentions.map((m, idx) => (
              <span
                key={`${m.msg_id}-${idx}`}
                className={`badge ${m.role === "rejected" || m.role === "deadline" ? "waiting" : ""}`}
              >
                <span className="mono">{m.msg_id}</span> · {formatSlotDate(m.resolved_date)}
                {m.window ? ` ${windowLabel(m.window)}` : ""} ({m.role.replace("_", " ")})
              </span>
            ))}
          </div>
        </section>
      )}

      {/* Chronological Multilingual Conversation */}
      <section className="panel" aria-label="Conversation transcript">
        <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 10 }}>
          Conversation ({snapshot.messages.length} messages)
        </div>
        <div className="thread-messages">
          {snapshot.messages.map((msg) => {
            const focused = activeEvidence?.msg_id === msg.id;
            const segments = segmentTextWithEvidence(msg.text, msg.id, activeEvidence);
            return (
              <div
                key={msg.id}
                ref={(el) => {
                  msgRefs.current[msg.id] = el;
                }}
                className={`msg-card ${msg.sender} ${focused ? "focused-msg" : ""}`}
              >
                <div className="msg-head">
                  <strong>{msg.sender === "customer" ? "Customer" : "Sharma Motors"}</strong>
                  <span className="mono">{msg.id}</span>
                  <span>{msg.channel === "sms" ? "SMS" : "WhatsApp"}</span>
                  {msg.type === "voice_note_transcript" && (
                    <span className="badge" style={{ padding: "0 5px", fontSize: 11 }}>
                      <Mic size={10} aria-hidden="true" /> Voice Note Transcript
                    </span>
                  )}
                  {msg.type === "forwarded" && (
                    <span className="badge security" style={{ padding: "0 5px", fontSize: 11 }}>
                      Forwarded
                    </span>
                  )}
                  <span className="mono">{formatDemoTimestamp(msg.ts)}</span>
                </div>
                <div className="msg-body">
                  {segments.map((seg, i) =>
                    seg.highlighted ? (
                      <mark
                        key={i}
                        className={`evidence-highlight ${seg.contradicting ? "contra" : ""}`}
                      >
                        {seg.text}
                      </mark>
                    ) : (
                      <span key={i}>{seg.text}</span>
                    ),
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </>
  );
}

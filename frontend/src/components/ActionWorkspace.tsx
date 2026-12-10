import { CalendarCheck, Check, Copy, RefreshCw, TrendingUp, UserCheck } from "lucide-react";
import { useEffect, useState, useRef } from "react";
import { cockpitClient } from "../api/cockpitClient";
import type {
  AvailabilityResponse,
  AvailabilitySlot,
  CockpitThreadRecord,
  HandoverStatus,
  SalesFollowUpStatus,
} from "../types/cockpit";
import {
  buildRecoveryReplyDraft,
  escalationReasonLabel,
  formatSlotDate,
  intentLabel,
  salesInterestLabel,
  windowLabel,
} from "../utils/formatters";

interface Props {
  record: CockpitThreadRecord;
  handoverPanelOpen: boolean;
  onToggleHandoverPanel: (open: boolean) => void;
  salesPanelOpen: boolean;
  onToggleSalesPanel: (open: boolean) => void;
  onRecordUpdated: (rec: CockpitThreadRecord) => void;
}

export function ActionWorkspace({
  record,
  handoverPanelOpen,
  onToggleHandoverPanel,
  salesPanelOpen,
  onToggleSalesPanel,
  onRecordUpdated,
}: Props) {
  const { snapshot, workflow, workflow_events } = record;
  const t = snapshot.official_ticket;
  const mounted = useRef(true);
  const availabilitySequence = useRef(0);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; ++availabilitySequence.current; };
  }, []);

  // Appointment recovery state
  const [availability, setAvailability] = useState<AvailabilityResponse | null>(null);
  const [availLoading, setAvailLoading] = useState(false);
  const [availError, setAvailError] = useState<string | null>(null);
  const [selectedSlot, setSelectedSlot] = useState<AvailabilitySlot | null>(null);
  const [replyLang, setReplyLang] = useState<"en" | "hinglish" | "hi">("hinglish");
  const [copiedReply, setCopiedReply] = useState(false);

  // Handover form state
  const [assignedTo, setAssignedTo] = useState(workflow.assigned_to ?? "Service Manager");
  const [handoverNote, setHandoverNote] = useState(workflow.handover_note ?? "");
  const [savingHandover, setSavingHandover] = useState(false);
  const [handoverError, setHandoverError] = useState<string | null>(null);

  // Sales form state
  const [salesNote, setSalesNote] = useState(workflow.sales_note ?? "");
  const [savingSales, setSavingSales] = useState(false);
  const [salesError, setSalesError] = useState<string | null>(null);

  // Internal note state
  const [noteInput, setNoteInput] = useState("");
  const [savingNote, setSavingNote] = useState(false);

  // Confirmed booking copy state
  const [copiedConf, setCopiedConf] = useState(false);

  useEffect(() => {
    setAvailability(null);
    setAvailError(null);
    setSelectedSlot(null);
    setCopiedReply(false);
    setCopiedConf(false);
    setAssignedTo(workflow.assigned_to ?? "Service Manager");
    setHandoverNote(workflow.handover_note ?? "");
    setSalesNote(workflow.sales_note ?? "");
    setHandoverError(null);
    setSalesError(null);
  }, [snapshot.thread_id, workflow.assigned_to, workflow.handover_note, workflow.sales_note]);

  const anchorDate =
    snapshot.booking_outcome.requested_date ||
    (snapshot.messages[snapshot.messages.length - 1]?.ts.slice(0, 10) ?? "2027-01-15");

  async function handleFetchSlots() {
    const sequence = ++availabilitySequence.current;
    setSelectedSlot(null);
    setAvailability(null);
    setAvailLoading(true);
    setAvailError(null);
    try {
      const res = await cockpitClient.getAvailability(anchorDate);
      if (!mounted.current || sequence !== availabilitySequence.current) return;
      setAvailability(res);
      if (!res.tool_unavailable && res.slots.length > 0) {
        setSelectedSlot(res.slots[0]);
      }
    } catch (err) {
      if (!mounted.current || sequence !== availabilitySequence.current) return;
      setAvailError(err instanceof Error ? err.message : "Could not check workshop slots.");
    } finally {
      if (mounted.current && sequence === availabilitySequence.current) setAvailLoading(false);
    }
  }

  async function handleCopyText(text: string, which: "reply" | "conf") {
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      }
      if (which === "reply") {
        setCopiedReply(true);
        setTimeout(() => setCopiedReply(false), 2000);
      } else {
        setCopiedConf(true);
        setTimeout(() => setCopiedConf(false), 2000);
      }
    } catch {
      // ignore if clipboard blocked
    }
  }

  async function submitHandover(nextStatus: HandoverStatus) {
    setSavingHandover(true);
    setHandoverError(null);
    try {
      const updated = await cockpitClient.updateHandover(snapshot.thread_id, {
        status: nextStatus,
        assigned_to: assignedTo,
        note: handoverNote,
      });
      if (mounted.current) onRecordUpdated(updated);
    } catch (err) {
      setHandoverError(err instanceof Error ? err.message : "Failed to save handover state.");
    } finally {
      setSavingHandover(false);
    }
  }

  async function submitSales(nextStatus: SalesFollowUpStatus) {
    setSavingSales(true);
    setSalesError(null);
    try {
      const updated = await cockpitClient.updateSales(snapshot.thread_id, {
        status: nextStatus,
        note: salesNote,
      });
      if (mounted.current) onRecordUpdated(updated);
    } catch (err) {
      setSalesError(err instanceof Error ? err.message : "Failed to save sales workflow.");
    } finally {
      setSavingSales(false);
    }
  }

  async function submitNote(e: React.FormEvent) {
    e.preventDefault();
    if (!noteInput.trim()) return;
    setSavingNote(true);
    try {
      const updated = await cockpitClient.addNote(snapshot.thread_id, noteInput.trim());
      setNoteInput("");
      if (mounted.current) onRecordUpdated(updated);
    } catch (err) {
      if (mounted.current) setHandoverError(err instanceof Error ? err.message : "Failed to save note.");
    } finally {
      setSavingNote(false);
    }
  }

  const custFirst = snapshot.customer.display_name?.split(" ")[0] || "Customer";
  const actual = snapshot.booking_outcome;
  const bookingConfirmMsg = actual.confirmed_date && actual.confirmed_window && !actual.pending_change && !actual.requires_revalidation
    ? `Sharma Motors Service: Confirmed ${snapshot.customer.vehicle_model ?? "service"} on ${formatSlotDate(actual.confirmed_date)} (${windowLabel(actual.confirmed_window)}). Booking Ref: ${t.booking.slot_id ?? ""} / Ticket ${t.booking.ticket_id ?? ""}.`
    : "Reservation details require workshop revalidation before sending a booking confirmation.";
  const replyDraft = buildRecoveryReplyDraft({
    lang: replyLang,
    customerName: snapshot.customer.display_name,
    vehicleModel: snapshot.customer.vehicle_model,
    selectedSlot,
    snapshot,
  });

  // Derive single obvious Primary Action per ticket state
  function renderPrimaryAction() {
    if (t.escalation.escalate) {
      return (
        <button
          type="button"
          className="btn btn-urgent"
          onClick={() => onToggleHandoverPanel(!handoverPanelOpen)}
        >
          <UserCheck size={15} aria-hidden="true" />
          {t.escalation.reason === "angry"
            ? "Request Immediate Assistance"
            : "Hand Over to Service Manager"}{" "}
          <span className="kbd-hint" style={{ background: "rgba(255,255,255,0.2)", color: "#fff", borderColor: "rgba(255,255,255,0.4)" }}>H</span>
        </button>
      );
    }
    if (snapshot.safe_mode.active || t.needs_human) {
      return (
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => onToggleHandoverPanel(!handoverPanelOpen)}
        >
          <UserCheck size={15} aria-hidden="true" />
          {t.booking.status === "awaiting_customer"
            ? "Ask Customer / Review Ambiguity"
            : "Verify Customer & Details"}{" "}
          <span className="kbd-hint" style={{ background: "rgba(255,255,255,0.2)", color: "#fff", borderColor: "rgba(255,255,255,0.4)" }}>H</span>
        </button>
      );
    }
    if (t.booking.status === "awaiting_customer") {
      return (
        <button type="button" className="btn btn-primary" onClick={handleFetchSlots} disabled={availLoading}>
          <RefreshCw size={14} aria-hidden="true" />
          {availLoading ? "Checking Open Bays..." : "Check Nearby Open Slots"}
        </button>
      );
    }
    if (t.booking.status === "booked") {
      return (
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => handleCopyText(bookingConfirmMsg, "conf")}
        >
          {copiedConf ? <Check size={14} aria-hidden="true" /> : <CalendarCheck size={14} aria-hidden="true" />}
          {copiedConf ? "Confirmation Copied" : "Copy Booking Confirmation"}
        </button>
      );
    }
    return (
      <button
        type="button"
        className="btn btn-primary"
        onClick={() => onToggleHandoverPanel(!handoverPanelOpen)}
      >
        <UserCheck size={14} aria-hidden="true" />
        Review &amp; Close {intentLabel(t.intent)}{" "}
        <span className="kbd-hint" style={{ background: "rgba(255,255,255,0.2)", color: "#fff", borderColor: "rgba(255,255,255,0.4)" }}>H</span>
      </button>
    );
  }

  const latestCustQuote =
    [...snapshot.messages].reverse().find((m) => m.sender === "customer")?.text ?? "";

  return (
    <section className="panel" aria-label="Advisor actions" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {(actual.pending_change || actual.requires_revalidation) && (
        <div role="status" className="banner safemode">
          <span>Recorded reservation: {actual.confirmed_date ? `${formatSlotDate(actual.confirmed_date)} ${windowLabel(actual.confirmed_window)}` : "date/window unverified"} ({actual.slot_id}). Requested change: {actual.requested_date ? `${formatSlotDate(actual.requested_date)} ${windowLabel(actual.requested_window)}` : t.intent}. {actual.authority_notice} {actual.pending_change ? "Human rescheduling assistance required; requested change has not been executed." : ""}</span>
        </div>
      )}
      {/* Primary Action Header */}
      <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
        <div>
          <div style={{ fontSize: 12, textTransform: "uppercase", letterSpacing: "0.04em", color: "var(--ink-tertiary)" }}>
            Next Advisor Action
          </div>
          <div style={{ fontWeight: 600, fontSize: 14, marginTop: 2 }}>
            {snapshot.recommended_action_summary}
          </div>
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          {renderPrimaryAction()}

          {t.sales_lead.is_lead && (
            <button
              type="button"
              className="btn btn-sales"
              onClick={() => onToggleSalesPanel(!salesPanelOpen)}
              title="Secondary workflow: Opportunity Radar (S)"
            >
              <TrendingUp size={14} aria-hidden="true" />
              Sales Desk ({salesInterestLabel(t.sales_lead.interest)}) <span className="kbd-hint">S</span>
            </button>
          )}
        </div>
      </div>

      {/* Appointment Recovery Workspace for awaiting_customer OR ambiguous slot */}
      {t.booking.status === "awaiting_customer" && (
        <div
          style={{
            border: "1px solid var(--status-waiting-border)",
            background: "var(--status-waiting-bg)",
            borderRadius: 6,
            padding: 12,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <div>
              <strong>Appointment Recovery Workspace</strong>
              <div style={{ fontSize: 12.5, color: "#78350F", marginTop: 2 }}>
                Requested:{" "}
                <span className="mono">
                  {snapshot.booking_outcome.requested_date
                    ? `${formatSlotDate(snapshot.booking_outcome.requested_date)} · ${windowLabel(snapshot.booking_outcome.requested_window)}`
                    : "Date / window incomplete or ambiguous"}
                </span>{" "}
                — Workshop bay unavailable, closed (Sunday), full, or requires confirmation. Never silently substituted.
              </div>
            </div>
            <button type="button" className="btn btn-sm" onClick={handleFetchSlots} disabled={availLoading}>
              <RefreshCw size={12} aria-hidden="true" />
              {availLoading ? "Checking..." : availability ? "Refresh Open Slots" : "Fetch Open Slots"}
            </button>
          </div>

          {availError && (
            <div style={{ marginTop: 8, color: "var(--status-urgent)", fontSize: 12.5 }}>
              {availError}
            </div>
          )}

          {availability && (
            <div style={{ marginTop: 10 }}>
              {availability.tool_unavailable && (
                <div style={{ color: "var(--status-urgent)", fontSize: 12.5, marginBottom: 6 }}>
                  {availability.reason}
                </div>
              )}
              {availability.slots.length === 0 && !availability.tool_unavailable ? (
                <div style={{ fontSize: 12.5, color: "var(--ink-secondary)" }}>
                  No open slots returned near <span className="mono">{availability.anchor_date}</span> (closed/full dates:{" "}
                  <span className="mono">{availability.closed_or_missing_dates.join(", ") || "none"}</span>).
                </div>
              ) : (
                <>
                  <div style={{ fontSize: 12, color: "#78350F", fontWeight: 600 }}>
                    Nearby Open Slots (Available at time of lookup — NOT reserved):
                  </div>
                  <div className="slot-grid">
                    {availability.slots.slice(0, 6).map((s) => (
                      <button
                        key={s.slot_id}
                        type="button"
                        className={`slot-option ${selectedSlot?.slot_id === s.slot_id ? "selected" : ""}`}
                        onClick={() => setSelectedSlot(s)}
                      >
                        <div style={{ fontWeight: 600 }}>
                          {formatSlotDate(s.date)} · {windowLabel(s.window)}
                        </div>
                        <div className="mono" style={{ fontSize: 11, color: "var(--ink-secondary)" }}>
                          {s.slot_id} · {s.remaining} bay{s.remaining === 1 ? "" : "s"} open
                        </div>
                      </button>
                    ))}
                  </div>
                </>
              )}
            </div>
          )}

          <div style={{ marginTop: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
              <span style={{ fontSize: 12, fontWeight: 600 }}>Reply Draft for {custFirst} (Copy &amp; send on WhatsApp/SMS):</span>
              <div style={{ display: "flex", gap: 4 }}>
                {(["en", "hinglish", "hi"] as const).map((lng) => (
                  <button
                    key={lng}
                    type="button"
                    className={`btn btn-sm ${replyLang === lng ? "btn-primary" : ""}`}
                    onClick={() => setReplyLang(lng)}
                  >
                    {lng === "en" ? "English" : lng === "hinglish" ? "Hinglish" : "हिंदी"}
                  </button>
                ))}
              </div>
            </div>
            <textarea readOnly className="reply-draft-box" value={replyDraft} aria-label="Customer reply draft" />
            <div style={{ marginTop: 6, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontSize: 11.5, color: "#78350F" }}>
                Manual copy only — Revora does not auto-send WhatsApp/SMS messages.
              </span>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={() => handleCopyText(replyDraft, "reply")}
              >
                {copiedReply ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
                {copiedReply ? "Copied to clipboard" : "Copy Reply Draft"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Human Handover Panel (Escalation / Review / Inquiry Resolution) */}
      {(handoverPanelOpen || workflow.handover_status !== "none") && (
        <div
          style={{
            border: "1px solid var(--border-strong)",
            background: "var(--bg-subtle)",
            borderRadius: 6,
            padding: 12,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <div>
              <strong>Human Handover &amp; Review Queue</strong>{" "}
              <span className={`badge ${workflow.handover_status !== "none" ? "confirmed" : ""}`}>
                {workflow.handover_status === "assigned_manager"
                  ? `Assigned to ${workflow.assigned_to || "Manager"}`
                  : workflow.handover_status === "acknowledged"
                    ? "Acknowledged"
                    : "Not yet handed over"}
              </span>
            </div>
            <span style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              Internal Demo Workflow · No external SMS/email sent
            </span>
          </div>

          <div style={{ marginTop: 8, fontSize: 12.5, color: "var(--ink-secondary)" }}>
            <strong>Reason:</strong>{" "}
            {t.escalation.escalate
              ? escalationReasonLabel(t.escalation.reason)
              : snapshot.human_review_reasons.join(", ") || `${intentLabel(t.intent)} resolution`}
            {latestCustQuote && (
              <div style={{ marginTop: 4 }}>
                <strong>Latest Customer Quote:</strong> &ldquo;{latestCustQuote.slice(0, 180)}&rdquo;
              </div>
            )}
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "180px 1fr", gap: 8, marginTop: 10 }}>
            <select
              aria-label="Assign handover role"
              value={assignedTo}
              onChange={(e) => setAssignedTo(e.target.value)}
              style={{ padding: "6px 8px", borderRadius: 4, border: "1px solid var(--border-strong)", background: "#fff" }}
            >
              <option value="Service Manager">Service Manager</option>
              <option value="Workshop Floor Lead">Workshop Floor Lead</option>
              <option value="Billing & Warranty Desk">Billing &amp; Warranty Desk</option>
            </select>
            <input
              type="text"
              value={handoverNote}
              onChange={(e) => setHandoverNote(e.target.value)}
              placeholder="Handover summary or advisor call note..."
              aria-label="Handover summary note"
              style={{ padding: "6px 9px", borderRadius: 4, border: "1px solid var(--border-strong)", background: "#fff" }}
            />
          </div>

          {handoverError && (
            <div style={{ marginTop: 6, color: "var(--status-urgent)", fontSize: 12 }}>{handoverError}</div>
          )}

          <div style={{ marginTop: 8, display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={savingHandover}
              onClick={() => submitHandover("assigned_manager")}
            >
              {savingHandover ? "Saving..." : "Assign to Manager Queue"}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={savingHandover}
              onClick={() => submitHandover("acknowledged")}
            >
              Mark Advisor Handled
            </button>
          </div>
        </div>
      )}

      {/* Opportunity Radar — Independent Sales Handover Workflow */}
      {t.sales_lead.is_lead && (salesPanelOpen || workflow.sales_status !== "new") && (
        <div
          style={{
            border: "1px solid var(--status-sales-border)",
            background: "var(--status-sales-bg)",
            borderRadius: 6,
            padding: 12,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <div>
              <strong style={{ color: "var(--status-sales)" }}>
                Opportunity Radar — {salesInterestLabel(t.sales_lead.interest)}
              </strong>{" "}
              <span className="badge sales">{workflow.sales_status.replaceAll("_", " ")}</span>
            </div>
            <span style={{ fontSize: 11.5, color: "var(--status-sales)" }}>
              Separate from Service Bay Workflow · Local Demo State
            </span>
          </div>

          {t.escalation.escalate && (
            <div style={{ marginTop: 6, fontSize: 12, color: "var(--status-urgent)", fontWeight: 600 }}>
              Priority Guard: Resolve customer&apos;s urgent {escalationReasonLabel(t.escalation.reason)} BEFORE pitching sales follow-up.
            </div>
          )}

          <div style={{ marginTop: 6, fontSize: 12.5 }}>
            <strong>Verified Customer Quote:</strong>{" "}
            {t.sales_lead.evidence.length > 0 ? `"${t.sales_lead.evidence.join('" / "')}"` : "No quote recorded"}
          </div>

          <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
            <input
              type="text"
              value={salesNote}
              onChange={(e) => setSalesNote(e.target.value)}
              placeholder="Sales handover note (model preference, budget context)..."
              aria-label="Sales handover note"
              style={{ flex: 1, minWidth: 220, padding: "6px 9px", borderRadius: 4, border: "1px solid var(--status-sales-border)", background: "#fff" }}
            />
            <button
              type="button"
              className="btn btn-sm btn-sales"
              disabled={savingSales}
              onClick={() => submitSales("handed_to_sales")}
            >
              Hand Off to Sales Desk
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={savingSales}
              onClick={() => submitSales("follow_up_scheduled")}
            >
              Schedule Follow-up
            </button>
          </div>
          {salesError && <div style={{ marginTop: 6, color: "var(--status-urgent)", fontSize: 12 }}>{salesError}</div>}
        </div>
      )}

      {/* Advisor Internal Notes & Local Audit Log */}
      <div style={{ borderTop: "1px solid var(--border-stone)", paddingTop: 10 }}>
        <form onSubmit={submitNote} style={{ display: "flex", gap: 8 }}>
          <input
            type="text"
            value={noteInput}
            onChange={(e) => setNoteInput(e.target.value)}
            placeholder="Add internal advisor note (persists locally across reloads)..."
            aria-label="Internal advisor note"
            style={{ flex: 1, padding: "6px 10px", borderRadius: 5, border: "1px solid var(--border-stone)", background: "var(--bg-subtle)" }}
          />
          <button type="submit" className="btn btn-sm" disabled={savingNote || !noteInput.trim()}>
            Save Note
          </button>
        </form>

        {(workflow.internal_notes.length > 0 || workflow_events.length > 0) && (
          <div style={{ marginTop: 10, display: "flex", flexDirection: "column", gap: 6 }}>
            {workflow.internal_notes.map((n) => (
              <div key={n.id} style={{ fontSize: 12.5, padding: "5px 8px", background: "var(--bg-subtle)", borderRadius: 4, border: "1px solid var(--border-stone)" }}>
                <strong>{n.author}:</strong> {n.text}
              </div>
            ))}
            {workflow_events.slice(0, 4).map((ev) => (
              <div key={ev.id} style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                <span className="mono">[{ev.created_at.slice(11, 19)}]</span> {ev.summary}
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

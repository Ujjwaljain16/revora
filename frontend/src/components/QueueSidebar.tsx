import { Mic, ShieldAlert } from "lucide-react";
import type { CockpitInboxItem, QueueKey } from "../types/cockpit";
import { formatDemoTimestamp, intentLabel, salesInterestLabel } from "../utils/formatters";

interface QueueTabsProps {
  activeQueue: QueueKey;
  counts: Record<QueueKey, number>;
  onSelectQueue: (q: QueueKey) => void;
}

const QUEUE_DEFS: Array<{ key: QueueKey; label: string; className?: string }> = [
  { key: "immediate_attention", label: "Needs Immediate Attention", className: "urgent-tab" },
  { key: "waiting_customer", label: "Waiting for Customer" },
  { key: "needs_review", label: "Needs Advisor Review" },
  { key: "confirmed", label: "Confirmed Bookings" },
  { key: "sales_opportunities", label: "Sales Opportunities", className: "sales-tab" },
  { key: "all", label: "All Tickets" },
];

export function QueueTabBar({ activeQueue, counts, onSelectQueue }: QueueTabsProps) {
  return (
    <nav className="queue-bar" aria-label="Advisor work queues">
      {QUEUE_DEFS.map((q) => {
        const count = counts[q.key] ?? 0;
        const active = activeQueue === q.key;
        return (
          <button
            key={q.key}
            type="button"
            role="tab"
            aria-selected={active}
            className={`queue-tab ${q.className ?? ""} ${active ? "active" : ""}`}
            onClick={() => onSelectQueue(q.key)}
          >
            <span>{q.label}</span>
            <span className={`queue-count ${count > 0 ? "nonzero" : ""}`}>{count}</span>
          </button>
        );
      })}
    </nav>
  );
}

interface QueueListProps {
  items: CockpitInboxItem[];
  selectedId: string | null;
  loading: boolean;
  searchQuery: string;
  onSelectThread: (id: string) => void;
  onClearFilters: () => void;
}

export function QueueList({
  items,
  selectedId,
  loading,
  searchQuery,
  onSelectThread,
  onClearFilters,
}: QueueListProps) {
  if (loading) {
    return (
      <aside className="queue-pane" aria-label="Ticket queue loading">
        <div style={{ padding: 20, color: "var(--ink-secondary)" }}>Loading shift queue...</div>
      </aside>
    );
  }

  if (items.length === 0) {
    return (
      <aside className="queue-pane" aria-label="Empty ticket queue">
        <div style={{ padding: 24, display: "flex", flexDirection: "column", gap: 10 }}>
          <strong style={{ fontSize: 14 }}>No tickets in this view</strong>
          <p style={{ margin: 0, color: "var(--ink-secondary)", fontSize: 13 }}>
            {searchQuery
              ? `No conversations matched "${searchQuery}".`
              : "All conversations in this queue have been triaged or belong to another view."}
          </p>
          <div>
            <button type="button" className="btn btn-sm" onClick={onClearFilters}>
              Show all tickets
            </button>
          </div>
        </div>
      </aside>
    );
  }

  return (
    <aside className="queue-pane" aria-label="Ticket queue">
      {items.map((item) => {
        const selected = item.thread_id === selectedId;
        return (
          <button
            key={item.thread_id}
            type="button"
            className={`queue-row ${selected ? "selected" : ""}`}
            onClick={() => onSelectThread(item.thread_id)}
            aria-current={selected ? "true" : undefined}
          >
            <div className="row-top">
              <span className="row-customer">{item.customer_display}</span>
              <span className="row-time mono">{formatDemoTimestamp(item.latest_ts)}</span>
            </div>

            <div className="row-vehicle">
              <span className="mono" style={{ fontSize: 11.5 }}>
                {item.vehicle_display ?? "Vehicle unverified"}
              </span>
              <span>·</span>
              <span>{item.channel === "sms" ? "SMS" : "WA"}</span>
              {item.has_voice_note && (
                <span style={{ display: "inline-flex", alignItems: "center", gap: 2 }}>
                  <Mic size={11} aria-hidden="true" /> Voice
                </span>
              )}
            </div>

            <div className="row-summary">{item.action_summary}</div>

            <div className="row-badges">
              {item.escalated && (
                <span className="badge urgent">
                  {item.escalation_reason === "safety_risk"
                    ? "Safety Risk"
                    : item.escalation_reason === "legal_threat"
                      ? "Legal Threat"
                      : "Angry Customer"}
                </span>
              )}
              {item.safe_mode_active && <span className="badge waiting">Safe Mode</span>}
              {!item.escalated && item.booking_status === "awaiting_customer" && (
                <span className="badge waiting">Needs Reply</span>
              )}
              {!item.escalated && !item.safe_mode_active && item.booking_status === "booked" && (
                <span className="badge confirmed">Booked</span>
              )}
              {!item.escalated && !item.safe_mode_active && item.booking_status === "not_needed" && (
                <span className="badge">
                  {item.needs_human ? "Needs Review" : `${intentLabel(item.intent)} · Open`}
                </span>
              )}
              {item.sales_is_lead && (
                <span className="badge sales">{salesInterestLabel(item.sales_interest)}</span>
              )}
              {item.injection_detected && (
                <span className="badge security" title="Suspicious instruction ignored">
                  <ShieldAlert size={11} aria-hidden="true" /> Security Note
                </span>
              )}
            </div>
          </button>
        );
      })}
    </aside>
  );
}

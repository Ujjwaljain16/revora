import { X } from "lucide-react";
import { useState } from "react";
import type { CockpitThreadRecord } from "../types/cockpit";

interface Props {
  open: boolean;
  record: CockpitThreadRecord | null;
  onClose: () => void;
}

type InspectorTab = "decision" | "evidence" | "timeline" | "usage" | "raw";

export function InspectorDrawer({ open, record, onClose }: Props) {
  const [tab, setTab] = useState<InspectorTab>("decision");

  if (!open || !record) return null;
  const { snapshot } = record;
  const t = snapshot.official_ticket;
  const allEvidence = [...snapshot.supporting_evidence, ...snapshot.contradicting_evidence];

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside
        className="inspector-drawer"
        role="dialog"
        aria-label="Flight Recorder Technical Inspector"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="drawer-head">
          <div>
            <strong>Flight Recorder &amp; Technical Inspector</strong>
            <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
              {t.thread_id} · {record.source_kind}
            </div>
          </div>
          <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Close inspector">
            <X size={14} /> Close
          </button>
        </div>

        <div className="queue-bar" style={{ borderBottom: "1px solid var(--border-stone)" }}>
          {(
            [
              ["decision", "Decision"],
              ["evidence", `Evidence (${allEvidence.length})`],
              ["timeline", `Timeline (${snapshot.flight_recorder_events.length})`],
              ["usage", "Usage"],
              ["raw", "Raw Ticket"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`queue-tab ${tab === key ? "active" : ""}`}
              onClick={() => setTab(key)}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="drawer-body">
          {tab === "decision" && (
            <>
              <div className="panel" style={{ padding: 12 }}>
                <div style={{ fontSize: 12, color: "var(--ink-tertiary)", textTransform: "uppercase" }}>
                  Semantic Extraction &amp; Policy Resolution
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginTop: 8, fontSize: 12.5 }}>
                  <div><strong>Model ID:</strong> <span className="mono">{record.model_id ?? "N/A"}</span></div>
                  <div><strong>Prompt:</strong> <span className="mono">{record.prompt_version ?? "N/A"}</span></div>
                  <div><strong>Identity State:</strong> <span className="mono">{snapshot.customer.identity_state}</span></div>
                  <div><strong>Commit Outcome:</strong> <span className="mono">{snapshot.booking_outcome.commit_outcome}</span></div>
                  <div><strong>Safe Mode:</strong> <span className="mono">{snapshot.safe_mode.active ? "ACTIVE" : "OFF"}</span></div>
                  <div><strong>Needs Human:</strong> <span className="mono">{String(t.needs_human)}</span></div>
                </div>
                {snapshot.safe_mode.reason && (
                  <div style={{ marginTop: 8, fontSize: 12, color: "var(--status-waiting)" }}>
                    <strong>Safe Mode Cause:</strong> <span className="mono">{snapshot.safe_mode.reason}</span>
                  </div>
                )}
              </div>

              <div className="panel" style={{ padding: 12 }}>
                <strong style={{ fontSize: 12.5 }}>Recorded Structural Review Reasons</strong>
                {snapshot.human_review_reasons.length === 0 ? (
                  <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", marginTop: 4 }}>None triggered.</div>
                ) : (
                  <ul style={{ margin: "6px 0 0 18px", padding: 0, fontSize: 12.5 }}>
                    {snapshot.human_review_reasons.map((r) => (
                      <li key={r} className="mono">{r}</li>
                    ))}
                  </ul>
                )}
              </div>
            </>
          )}

          {tab === "evidence" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {allEvidence.length === 0 ? (
                <div style={{ fontSize: 13, color: "var(--ink-secondary)" }}>No EvidenceItems recorded.</div>
              ) : (
                allEvidence.map((ev, i) => (
                  <div key={i} className="panel" style={{ padding: 10, fontSize: 12.5 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                      <span className={`badge ${ev.stance === "contradicting" ? "waiting" : "confirmed"}`}>
                        {ev.stance} · {ev.referenced_field}
                      </span>
                      <span className="mono" style={{ fontSize: 11, color: "var(--ink-secondary)" }}>
                        {ev.rule_id ?? ""}
                      </span>
                    </div>
                    <div style={{ marginTop: 6 }}>
                      <strong>{ev.speaker}</strong> ({ev.msg_id ?? "rule"}
                      {typeof ev.char_start === "number" ? ` [${ev.char_start}:${ev.char_end}]` : ""}):{" "}
                      {ev.exact_quote ? `"${ev.exact_quote}"` : "—"}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "timeline" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {snapshot.flight_recorder_events.length === 0 ? (
                <div className="panel" style={{ padding: 12, fontSize: 12.5, color: "var(--ink-secondary)" }}>
                  Seeded saved summary: detailed per-step Flight Recorder trace is captured live on <code>POST /process</code> or New Thread simulator runs. No fake execution events are synthesized.
                </div>
              ) : (
                snapshot.flight_recorder_events.map((ev, idx) => (
                  <div key={idx} className="panel" style={{ padding: "8px 10px", fontSize: 12 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                      <strong className="mono">{ev.event_type}</strong>
                      <span className="mono" style={{ color: "var(--ink-secondary)" }}>{ev.elapsed_ms} ms</span>
                    </div>
                    <div style={{ color: "var(--ink-secondary)", marginTop: 2 }}>
                      stage=<span className="mono">{ev.stage}</span> · outcome=<span className="mono">{ev.outcome}</span>
                      {ev.rule_id ? <> · rule=<span className="mono">{ev.rule_id}</span></> : null}
                    </div>
                    {Object.keys(ev.metadata).length > 0 && (
                      <div className="mono" style={{ fontSize: 11, color: "var(--ink-tertiary)", marginTop: 4 }}>
                        {JSON.stringify(ev.metadata)}
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "usage" && (
            <div className="panel" style={{ padding: 12, fontSize: 13, display: "grid", gap: 8 }}>
              <div><strong>LLM Calls:</strong> <span className="mono">{snapshot.usage_telemetry.llm_calls}</span></div>
              <div>
                <strong>Prompt Tokens:</strong>{" "}
                <span className="mono">
                  {snapshot.usage_telemetry.usage_available
                    ? snapshot.usage_telemetry.prompt_tokens
                    : `${snapshot.usage_telemetry.prompt_tokens} (partial / retry failed usage unavailable)`}
                </span>
              </div>
              <div>
                <strong>Completion Tokens:</strong>{" "}
                <span className="mono">
                  {snapshot.usage_telemetry.usage_available
                    ? snapshot.usage_telemetry.completion_tokens
                    : `${snapshot.usage_telemetry.completion_tokens} (partial / unavailable)`}
                </span>
              </div>
              <div>
                <strong>Reasoning Tokens:</strong>{" "}
                <span className="mono">{snapshot.usage_telemetry.reasoning_tokens ?? "n/a"}</span>
              </div>
              <div>
                <strong>Total Processing Latency:</strong>{" "}
                <span className="mono">{record.latency_ms != null ? `${record.latency_ms} ms` : "n/a"}</span>
              </div>
              <div>
                <strong>Tool Operations Recorded:</strong>{" "}
                <span className="mono">{snapshot.usage_telemetry.tool_calls_recorded}</span>
              </div>
            </div>
          )}

          {tab === "raw" && (
            <pre className="json-view">{JSON.stringify(t, null, 2)}</pre>
          )}
        </div>
      </aside>
    </div>
  );
}

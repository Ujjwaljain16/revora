import { X } from "lucide-react";

interface Props {
  open: boolean;
  onClose: () => void;
}

export function ShortcutsModal({ open, onClose }: Props) {
  if (!open) return null;
  const rows = [
    ["J / K", "Move to next / previous ticket in queue"],
    ["/", "Focus search box"],
    ["H", "Toggle Human Handover / Review panel"],
    ["S", "Toggle Sales Desk handover panel (when lead exists)"],
    ["I", "Toggle Flight Recorder technical inspector"],
    ["N", "Open New Thread live simulator"],
    ["Esc", "Close active drawer or modal"],
  ];

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-panel" style={{ maxWidth: 460 }} role="dialog" aria-label="Keyboard shortcuts" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <strong>Keyboard Shortcuts</strong>
          <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Close shortcuts">
            <X size={14} />
          </button>
        </div>
        <div className="modal-body">
          {rows.map(([k, desc]) => (
            <div key={k} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
              <span>{desc}</span>
              <span className="kbd-hint">{k}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

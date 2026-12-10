import { Keyboard, Plus, RotateCcw, Search, Terminal, X } from "lucide-react";
import type { RefObject } from "react";
import type { CockpitMeta } from "../types/cockpit";

interface ShiftBarProps {
  meta: CockpitMeta | null;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  searchInputRef: RefObject<HTMLInputElement>;
  onOpenSimulator: () => void;
  onToggleInspector: () => void;
  onToggleShortcuts: () => void;
  onResetDemo: () => void;
  resetting: boolean;
  onNavigateOverview?: () => void;
}

export function ShiftBar({
  meta,
  searchQuery,
  onSearchChange,
  searchInputRef,
  onOpenSimulator,
  onToggleInspector,
  onToggleShortcuts,
  onResetDemo,
  resetting,
  onNavigateOverview,
}: ShiftBarProps) {
  const safeMode = meta?.quota_breaker_open || !meta?.model_configured;

  return (
    <header className="shift-bar">
      <div className="brand-cluster">
        {onNavigateOverview ? (
          <a
            href="/"
            className="brand-mark"
            style={{ textDecoration: "none", color: "inherit" }}
            title="Back to Revora overview (/)"
            onClick={(e) => {
              e.preventDefault();
              onNavigateOverview();
            }}
          >
            <span className="brand-dot" aria-hidden="true" />
            REVORA
          </a>
        ) : (
          <span className="brand-mark" title="Revora Service Desk">
            <span className="brand-dot" aria-hidden="true" />
            REVORA
          </span>
        )}
        <span className="dealer-divider" aria-hidden="true" />
        <span className="dealer-name">{meta?.dealership ?? "Sharma Motors Service, Bengaluru"}</span>
        {onNavigateOverview && (
          <button
            type="button"
            className="btn btn-sm"
            style={{ padding: "2px 8px", fontSize: 12 }}
            onClick={onNavigateOverview}
            title="View product overview page (/)"
          >
            Overview
          </button>
        )}
        <span
          className={`env-pill ${safeMode ? "safe" : "live-ok"}`}
          title={meta?.quota_breaker_reason ?? "System availability"}
        >
          {safeMode ? "Safe Mode Active" : "AI Assistant Ready"}
        </span>
        <span className="env-pill" title={meta?.demo_mode_notice}>
          Demo Data · Jan 12–25, 2027
        </span>
      </div>

      <div className="shift-actions">
        <div className="search-box">
          <Search size={14} className="search-icon" aria-hidden="true" />
          <input
            ref={searchInputRef}
            type="search"
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Search name, plate, ticket (/)"
            aria-label="Search tickets and conversations"
          />
          {searchQuery && (
            <button
              type="button"
              className="search-clear"
              onClick={() => onSearchChange("")}
              aria-label="Clear search"
            >
              <X size={13} />
            </button>
          )}
        </div>

        <button type="button" className="btn btn-primary btn-sm" onClick={onOpenSimulator}>
          <Plus size={14} aria-hidden="true" />
          New Thread
        </button>

        <button
          type="button"
          className="btn btn-sm"
          onClick={onResetDemo}
          disabled={resetting}
          title="Restore clean demo samples"
        >
          <RotateCcw size={13} aria-hidden="true" />
          {resetting ? "Resetting..." : "Reset Demo"}
        </button>

        <button
          type="button"
          className="btn btn-sm"
          onClick={onToggleShortcuts}
          aria-label="Keyboard shortcuts"
          title="Keyboard shortcuts (?)"
        >
          <Keyboard size={14} aria-hidden="true" />
        </button>

        <button
          type="button"
          className="btn btn-sm"
          onClick={onToggleInspector}
          title="Toggle Technical Inspector (I)"
        >
          <Terminal size={13} aria-hidden="true" />
          Inspector <span className="kbd-hint">I</span>
        </button>
      </div>
    </header>
  );
}

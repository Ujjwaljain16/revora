import { useCallback, useEffect, useRef, useState } from "react";
import { cockpitClient } from "../api/cockpitClient";
import { ActionWorkspace } from "../components/ActionWorkspace";
import { EvidenceLensThread } from "../components/EvidenceLensThread";
import { InspectorDrawer } from "../components/InspectorDrawer";
import { QueueList, QueueTabBar } from "../components/QueueSidebar";
import { ShiftBar } from "../components/ShiftBar";
import { ShortcutsModal } from "../components/ShortcutsModal";
import { SimulatorModal } from "../components/SimulatorModal";
import type {
  CockpitInboxItem,
  CockpitMeta,
  CockpitThreadRecord,
  EvidenceItem,
  QueueKey,
} from "../types/cockpit";

const EMPTY_COUNTS: Record<QueueKey, number> = {
  immediate_attention: 0,
  waiting_customer: 0,
  needs_review: 0,
  confirmed: 0,
  sales_opportunities: 0,
  all: 0,
};

interface CockpitPageProps {
  initialThreadId?: string | null;
  onNavigate?: (path: string) => void;
}

export function CockpitPage({ initialThreadId, onNavigate }: CockpitPageProps) {
  const [meta, setMeta] = useState<CockpitMeta | null>(null);
  const [activeQueue, setActiveQueue] = useState<QueueKey>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [counts, setCounts] = useState<Record<QueueKey, number>>(EMPTY_COUNTS);
  const [items, setItems] = useState<CockpitInboxItem[]>([]);
  const [inboxLoading, setInboxLoading] = useState(true);
  const [inboxError, setInboxError] = useState<string | null>(null);

  const [selectedId, setSelectedId] = useState<string | null>(initialThreadId ?? null);
  const [activeRecord, setActiveRecord] = useState<CockpitThreadRecord | null>(null);
  const [threadLoading, setThreadLoading] = useState(false);
  const [threadError, setThreadError] = useState<string | null>(null);

  const [activeEvidence, setActiveEvidence] = useState<EvidenceItem | null>(null);
  const [handoverPanelOpen, setHandoverPanelOpen] = useState(false);
  const [salesPanelOpen, setSalesPanelOpen] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [simulatorOpen, setSimulatorOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [advisorLoginOpen, setAdvisorLoginOpen] = useState(false);
  const [advisorToken, setAdvisorToken] = useState("");
  const [advisorError, setAdvisorError] = useState<string | null>(null);

  const searchInputRef = useRef<HTMLInputElement>(null);
  const initialConsumedRef = useRef(false);
  const inboxSequence = useRef(0);
  const currentSelected = useRef(selectedId);
  currentSelected.current = selectedId;
  const [resetEpoch, setResetEpoch] = useState(0);

  const loadInbox = useCallback(
    async (queue: QueueKey, query: string, preferredId?: string | null) => {
      const sequence = ++inboxSequence.current;
      setInboxLoading(true);
      setInboxError(null);
      try {
        const res = await cockpitClient.getInbox(queue, query);
        if (sequence !== inboxSequence.current) return;
        setCounts(res.counts);
        setItems(res.items);
        if (preferredId && res.items.some((x) => x.thread_id === preferredId)) {
          setSelectedId(preferredId);
        } else if (res.items.length > 0) {
          setSelectedId((cur) =>
            cur && res.items.some((x) => x.thread_id === cur) ? cur : res.items[0].thread_id,
          );
        } else {
          setSelectedId(null);
          setActiveRecord(null);
        }
      } catch (err) {
        if (sequence !== inboxSequence.current) return;
        setInboxError(err instanceof Error ? err.message : "Failed to load shift queue.");
      } finally {
        if (sequence === inboxSequence.current) setInboxLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    cockpitClient.getMeta().then(setMeta).catch(() => null);
  }, []);

  useEffect(() => {
    const preferred = !initialConsumedRef.current ? initialThreadId : undefined;
    if (!initialConsumedRef.current && initialThreadId) {
      initialConsumedRef.current = true;
    }
    void loadInbox(activeQueue, searchQuery, preferred);
  }, [activeQueue, searchQuery, loadInbox, initialThreadId]);

  useEffect(() => {
    if (!selectedId) { setActiveRecord(null); setThreadLoading(false); return; }
    let cancelled = false;
    setThreadLoading(true);
    setThreadError(null);
    setActiveEvidence(null);
    setHandoverPanelOpen(false);
    setSalesPanelOpen(false);

    cockpitClient
      .getThread(selectedId)
      .then((rec) => {
        if (!cancelled) {
          setActiveRecord(rec);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setThreadError(err instanceof Error ? err.message : "Failed to load thread details.");
        }
      })
      .finally(() => {
        if (!cancelled) setThreadLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [selectedId, resetEpoch]);

  const handleRecordUpdated = useCallback(
    (rec: CockpitThreadRecord) => {
      if (currentSelected.current !== rec.snapshot.thread_id) return;
      setActiveRecord(rec);
      void loadInbox(activeQueue, searchQuery, rec.snapshot.thread_id);
    },
    [activeQueue, searchQuery, loadInbox],
  );

  const handleSimulated = useCallback(
    (rec: CockpitThreadRecord) => {
      setSimulatorOpen(false);
      setActiveQueue("all");
      setSearchQuery("");
      setActiveRecord(rec);
      setSelectedId(rec.snapshot.thread_id);
      cockpitClient.getMeta().then(setMeta).catch(() => null);
      void loadInbox("all", "", rec.snapshot.thread_id);
    },
    [loadInbox],
  );

  const handleResetDemo = useCallback(async () => {
    ++inboxSequence.current;
    setSelectedId(null);
    setActiveRecord(null);
    setActiveEvidence(null);
    setResetEpoch((v) => v + 1);
    setResetting(true);
    try {
      await cockpitClient.resetDemo();
      setActiveQueue("all");
      setSearchQuery("");
      await loadInbox("all", "");
    } catch (err) {
      setInboxError(err instanceof Error ? err.message : "Could not reset demo.");
    } finally {
      setResetting(false);
    }
  }, [loadInbox]);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      const inInput = tag === "input" || tag === "textarea" || tag === "select" || target?.isContentEditable;

      if (e.key === "Escape") {
        if (simulatorOpen) setSimulatorOpen(false);
        else if (shortcutsOpen) setShortcutsOpen(false);
        else if (inspectorOpen) setInspectorOpen(false);
        else if (handoverPanelOpen) setHandoverPanelOpen(false);
        else if (salesPanelOpen) setSalesPanelOpen(false);
        return;
      }

      if (inInput) return;

      if (e.key === "/") {
        e.preventDefault();
        searchInputRef.current?.focus();
        return;
      }
      if (e.key === "?") {
        e.preventDefault();
        setShortcutsOpen((v) => !v);
        return;
      }
      if (e.key === "i" || e.key === "I") {
        e.preventDefault();
        setInspectorOpen((v) => !v);
        return;
      }
      if (e.key === "n" || e.key === "N") {
        e.preventDefault();
        setSimulatorOpen(true);
        return;
      }
      if (e.key === "h" || e.key === "H") {
        e.preventDefault();
        if (activeRecord) setHandoverPanelOpen((v) => !v);
        return;
      }
      if (e.key === "s" || e.key === "S") {
        if (activeRecord?.snapshot.official_ticket.sales_lead.is_lead) {
          e.preventDefault();
          setSalesPanelOpen((v) => !v);
        }
        return;
      }
      if (e.key === "j" || e.key === "J" || e.key === "ArrowDown") {
        if (items.length === 0) return;
        e.preventDefault();
        const idx = items.findIndex((x) => x.thread_id === selectedId);
        const nextIdx = idx < items.length - 1 ? idx + 1 : 0;
        setSelectedId(items[nextIdx].thread_id);
        return;
      }
      if (e.key === "k" || e.key === "K" || e.key === "ArrowUp") {
        if (items.length === 0) return;
        e.preventDefault();
        const idx = items.findIndex((x) => x.thread_id === selectedId);
        const prevIdx = idx > 0 ? idx - 1 : items.length - 1;
        setSelectedId(items[prevIdx].thread_id);
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    items,
    selectedId,
    activeRecord,
    simulatorOpen,
    shortcutsOpen,
    inspectorOpen,
    handoverPanelOpen,
    salesPanelOpen,
  ]);

  return (
    <div className="cockpit-shell">
      <ShiftBar
        meta={meta}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        searchInputRef={searchInputRef}
        onOpenSimulator={() => setSimulatorOpen(true)}
        onToggleInspector={() => setInspectorOpen((v) => !v)}
        onToggleShortcuts={() => setShortcutsOpen((v) => !v)}
        onResetDemo={handleResetDemo}
        resetting={resetting}
        onNavigateOverview={onNavigate ? () => onNavigate("/") : undefined}
      />

      <div style={{ padding: "4px 16px", display: "flex", gap: 8 }}>
        <button className="btn btn-sm" onClick={() => setAdvisorLoginOpen((v) => !v)}>Advisor sign in</button>
        <button className="btn btn-sm" onClick={async () => {
          await fetch("/api/cockpit/advisor/logout", { method: "POST" });
          window.location.reload();
        }}>Sign out</button>
        {advisorLoginOpen && <form onSubmit={async (e) => {
          e.preventDefault(); setAdvisorError(null);
          const response = await fetch("/api/cockpit/advisor/login", { method: "POST",
            headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: advisorToken }) });
          setAdvisorToken("");
          if (response.ok) window.location.reload();
          else setAdvisorError("Advisor sign in failed.");
        }}>
          <input type="password" autoComplete="current-password" aria-label="Advisor access token" value={advisorToken} onChange={(e) => setAdvisorToken(e.target.value)} />
          <button type="submit" className="btn btn-sm">Sign in</button>
          {advisorError && <span role="alert">{advisorError}</span>}
        </form>}
      </div>

      <QueueTabBar activeQueue={activeQueue} counts={counts} onSelectQueue={setActiveQueue} />

      <main className="workbench">
        <QueueList
          items={items}
          selectedId={selectedId}
          loading={inboxLoading}
          searchQuery={searchQuery}
          onSelectThread={setSelectedId}
          onClearFilters={() => {
            setActiveQueue("all");
            setSearchQuery("");
          }}
        />

        <div className="detail-pane">
          {inboxError && (
            <div className="banner safemode" role="alert">
              <span>{inboxError}</span>
              <button type="button" className="btn btn-sm" onClick={() => loadInbox(activeQueue, searchQuery)}>
                Retry
              </button>
            </div>
          )}

          {threadLoading && !activeRecord && (
            <div className="panel" style={{ color: "var(--ink-secondary)" }}>Loading conversation details...</div>
          )}

          {threadError && (
            <div className="panel" style={{ color: "var(--status-urgent)" }}>
              Could not load conversation: {threadError}
            </div>
          )}

          {!threadLoading && !activeRecord && !threadError && (
            <div className="panel">
              <strong>Select a conversation from the work queue</strong>
              <p style={{ margin: "6px 0 0", color: "var(--ink-secondary)", fontSize: 13 }}>
                Use <span className="kbd-hint">J</span> / <span className="kbd-hint">K</span> to step through tickets or click <strong>New Thread</strong> to run a live conversation.
              </p>
            </div>
          )}

          {activeRecord && activeRecord.snapshot.thread_id === selectedId && (
            <>
              <EvidenceLensThread
                record={activeRecord}
                activeEvidence={activeEvidence}
                onSelectEvidence={setActiveEvidence}
                onOpenInspector={() => setInspectorOpen(true)}
              />
              <ActionWorkspace
                key={`${activeRecord.snapshot.thread_id}:${resetEpoch}`}
                record={activeRecord}
                handoverPanelOpen={handoverPanelOpen}
                onToggleHandoverPanel={setHandoverPanelOpen}
                salesPanelOpen={salesPanelOpen}
                onToggleSalesPanel={setSalesPanelOpen}
                onRecordUpdated={handleRecordUpdated}
              />
            </>
          )}
        </div>
      </main>

      <InspectorDrawer
        open={inspectorOpen}
        record={activeRecord}
        onClose={() => setInspectorOpen(false)}
      />

      <SimulatorModal
        key={resetEpoch}
        open={simulatorOpen}
        onClose={() => setSimulatorOpen(false)}
        onSimulated={handleSimulated}
      />

      <ShortcutsModal open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />
    </div>
  );
}

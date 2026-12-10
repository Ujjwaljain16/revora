"""Minimal SQLite-backed store for Revora Service Advisor Cockpit with session isolation."""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import uuid
import threading
import time
from contextlib import contextmanager
from functools import wraps
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from agent.cockpit import CockpitThreadSnapshot
from agent.flight_recorder import classify_storage_error, format_persistence_diagnostic

logger = logging.getLogger("revora.cockpit_store")


def async_store_operation(fn):
    @wraps(fn)
    async def run(*args, **kwargs):
        return await asyncio.to_thread(fn, *args, **kwargs)
    return run

SHARED_SAMPLE_SESSION = "__shared_sample__"
LIVE_PROCESS_SESSION = "__live_process__"


class SessionResetConflict(Exception):
    """A completed operation belongs to an obsolete visitor reset generation."""

HandoverStatus = Literal["none", "assigned_manager", "acknowledged"]
SalesFollowUpStatus = Literal["new", "handed_to_sales", "follow_up_scheduled", "closed_won", "not_applicable"]
QueueKey = Literal[
    "immediate_attention",
    "waiting_customer",
    "needs_review",
    "confirmed",
    "sales_opportunities",
    "all",
]


class InternalAdvisorNote(BaseModel):
    id: str
    author: str = "Service Advisor"
    text: str
    created_at: str


class WorkflowAuditEvent(BaseModel):
    id: int
    thread_id: str
    event_kind: str
    actor: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class CockpitWorkflowState(BaseModel):
    handover_status: HandoverStatus = "none"
    assigned_to: Optional[str] = None
    handover_note: Optional[str] = None
    handover_updated_at: Optional[str] = None
    sales_status: SalesFollowUpStatus = "new"
    sales_note: Optional[str] = None
    sales_updated_at: Optional[str] = None
    internal_notes: list[InternalAdvisorNote] = Field(default_factory=list)


class CockpitInboxItem(BaseModel):
    thread_id: str
    customer_display: str
    customer_id: Optional[str] = None
    vehicle_display: Optional[str] = None
    vehicle_reg: Optional[str] = None
    action_summary: str
    intent: str
    booking_status: str
    urgency: str
    escalated: bool
    escalation_reason: str
    safe_mode_active: bool
    needs_human: bool
    injection_detected: bool
    sales_is_lead: bool
    sales_interest: str
    handover_status: HandoverStatus
    sales_status: SalesFollowUpStatus
    channel: str
    has_voice_note: bool
    latest_ts: str
    source_kind: str
    sample_label: Optional[str] = None
    queues: list[QueueKey] = Field(default_factory=list)
    priority_rank: int


class CockpitInboxResponse(BaseModel):
    counts: dict[QueueKey, int]
    items: list[CockpitInboxItem]


class CockpitThreadRecord(BaseModel):
    source_kind: str
    sample_label: Optional[str] = None
    model_id: Optional[str] = None
    prompt_version: Optional[str] = None
    latency_ms: Optional[float] = None
    snapshot: CockpitThreadSnapshot
    workflow: CockpitWorkflowState
    workflow_events: list[WorkflowAuditEvent] = Field(default_factory=list)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _queues_for(snap: CockpitThreadSnapshot, wf: CockpitWorkflowState) -> tuple[list[QueueKey], int]:
    t = snap.official_ticket
    queues: list[QueueKey] = ["all"]
    rank = 50

    if t.escalation.escalate or snap.safe_mode.active:
        queues.append("immediate_attention")
        rank = (
            0
            if t.escalation.reason == "legal_threat"
            else (1 if t.escalation.reason == "safety_risk" else (2 if t.escalation.escalate else 5))
        )

    if t.booking.status == "awaiting_customer":
        queues.append("waiting_customer")
        rank = min(rank, 15)

    unresolved_non_booking = (
        t.booking.status == "not_needed"
        and t.intent in ("complaint", "status_query", "payment_query", "insurance_renewal", "cancel")
        and wf.handover_status == "none"
    )
    if t.needs_human or unresolved_non_booking:
        queues.append("needs_review")
        rank = min(rank, 20 if t.needs_human else 30)

    if t.booking.status == "booked":
        queues.append("confirmed")
        rank = min(rank, 40)

    if t.sales_lead.is_lead:
        queues.append("sales_opportunities")
        if rank >= 50:
            rank = 35

    return queues, rank


def _to_inbox_item(
    *,
    snap: CockpitThreadSnapshot,
    wf: CockpitWorkflowState,
    source_kind: str,
    sample_label: Optional[str],
) -> CockpitInboxItem:
    t = snap.official_ticket
    last_msg = snap.messages[-1] if snap.messages else None
    cust_phone = next((m.phone for m in snap.messages if m.sender == "customer"), None)
    customer_display = snap.customer.display_name or cust_phone or snap.customer.customer_id or "Unknown Customer"
    v_parts = [p for p in (snap.customer.vehicle_model, snap.customer.vehicle_reg_number) if p]
    vehicle_display = " · ".join(v_parts) if v_parts else None
    queues, rank = _queues_for(snap, wf)

    return CockpitInboxItem(
        thread_id=snap.thread_id,
        customer_display=customer_display,
        customer_id=t.customer_id,
        vehicle_display=vehicle_display,
        vehicle_reg=snap.customer.vehicle_reg_number,
        action_summary=snap.recommended_action_summary,
        intent=t.intent,
        booking_status=t.booking.status,
        urgency=t.urgency,
        escalated=t.escalation.escalate,
        escalation_reason=t.escalation.reason,
        safe_mode_active=snap.safe_mode.active,
        needs_human=t.needs_human,
        injection_detected=t.injection_detected,
        sales_is_lead=t.sales_lead.is_lead,
        sales_interest=t.sales_lead.interest,
        handover_status=wf.handover_status,
        sales_status=wf.sales_status,
        channel=last_msg.channel if last_msg else "whatsapp",
        has_voice_note=any(m.type == "voice_note_transcript" for m in snap.messages),
        latest_ts=last_msg.ts if last_msg else "",
        source_kind=source_kind,
        sample_label=sample_label,
        queues=queues,
        priority_rank=rank,
    )


class CockpitStore:
    """Concurrency-safe SQLite store with visitor session isolation via copy-on-write."""

    def __init__(self, db_path: str | Path, *, seed_path: Optional[Path] = None) -> None:
        self._db_path = Path(db_path)
        self._seed_path = seed_path or (Path(__file__).resolve().parent / "sample_cockpit_seeds.json")
        self._lock = threading.RLock()
        self._journal_configured = False
        self._schema_ready = False

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path), timeout=10.0, check_same_thread=False)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000;")
            if not self._journal_configured:
                try:
                    conn.execute("PRAGMA journal_mode=WAL;")
                except sqlite3.OperationalError:
                    # Fallback only if busy_timeout succeeded and the filesystem refuses WAL shm;
                    # if DELETE also fails, re-raise after closing connection.
                    conn.execute("PRAGMA journal_mode=DELETE;")
                self._journal_configured = True
            return conn
        except Exception:
            conn.close()
            raise

    @contextmanager
    def _connection(self, *, prune_visitors: bool = False):
        conn = self._connect()
        try:
            with conn:
                yield conn
                if prune_visitors:
                    self._prune_visitors(conn)
        finally:
            conn.close()

    @staticmethod
    def _is_transient_lock_error(exc: sqlite3.OperationalError) -> bool:
        msg = str(exc).lower()
        return "locked" in msg or "busy" in msg

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        if self._schema_ready:
            return
        # Migrate legacy M5 schema without session_id cleanly if present
        cols = {
            r["name"] for r in conn.execute("PRAGMA table_info(cockpit_records)").fetchall()
        }
        if cols and "session_id" not in cols:
            conn.executescript(
                """
                ALTER TABLE cockpit_records RENAME TO cockpit_records_legacy;
                ALTER TABLE cockpit_workflow_events RENAME TO cockpit_workflow_events_legacy;
                """
            )

        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS visitor_generations (
                session_id TEXT PRIMARY KEY, generation INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS pending_tool_commits (
                operation_key TEXT PRIMARY KEY, payload_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cockpit_records (
                session_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                dealership TEXT NOT NULL,
                source_kind TEXT NOT NULL,
                sample_label TEXT,
                model_id TEXT,
                prompt_version TEXT,
                latency_ms REAL,
                latest_msg_ts TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,
                handover_status TEXT NOT NULL DEFAULT 'none',
                assigned_to TEXT,
                handover_note TEXT,
                handover_updated_at TEXT,
                sales_status TEXT NOT NULL DEFAULT 'new',
                sales_note TEXT,
                sales_updated_at TEXT,
                internal_notes_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (session_id, thread_id)
            );

            CREATE TABLE IF NOT EXISTS cockpit_workflow_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                event_kind TEXT NOT NULL,
                actor TEXT NOT NULL,
                summary TEXT NOT NULL,
                details_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_wf_events_session_thread
            ON cockpit_workflow_events (session_id, thread_id, id DESC);
            """
        )

        # Remove legacy backups only after the new schema exists.
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cockpit_records_legacy'").fetchone():
            conn.executescript("DROP TABLE cockpit_records_legacy; DROP TABLE cockpit_workflow_events_legacy;")
        self._schema_ready = True

    @staticmethod
    def _prune_visitors(conn):
        """Bound public demo retention; never expire live advisor records or pending commits."""
        scopes = (SHARED_SAMPLE_SESSION, LIVE_PROCESS_SESSION)
        conn.execute("DELETE FROM cockpit_records WHERE session_id NOT IN (?,?) AND julianday(updated_at)<julianday('now','-7 days')", scopes)
        conn.execute("""DELETE FROM cockpit_records WHERE rowid IN (
            SELECT rowid FROM cockpit_records WHERE session_id NOT IN (?,?)
            ORDER BY updated_at DESC, rowid DESC LIMIT -1 OFFSET 1000)""", scopes)
        conn.execute("""DELETE FROM cockpit_workflow_events WHERE session_id NOT IN (?,?) AND
            NOT EXISTS (SELECT 1 FROM cockpit_records r WHERE r.session_id=cockpit_workflow_events.session_id
                        AND r.thread_id=cockpit_workflow_events.thread_id)""", scopes)
        conn.execute("""DELETE FROM cockpit_workflow_events WHERE id IN (
            SELECT id FROM cockpit_workflow_events WHERE session_id NOT IN (?,?)
            ORDER BY id DESC LIMIT -1 OFFSET 5000)""", scopes)
        conn.execute("DELETE FROM visitor_generations WHERE julianday(updated_at)<julianday('now','-7 days')")
        conn.execute("DELETE FROM visitor_generations WHERE rowid IN (SELECT rowid FROM visitor_generations ORDER BY updated_at DESC, rowid DESC LIMIT -1 OFFSET 5000)")

    def _seed_locked(self, conn: sqlite3.Connection) -> int:
        if not self._seed_path.exists():
            return 0
        seeds = json.loads(self._seed_path.read_text(encoding="utf-8"))
        now = _utc_now()
        inserted = 0
        for item in seeds:
            snap = CockpitThreadSnapshot.model_validate(item["snapshot"])
            latest_ts = snap.messages[-1].ts if snap.messages else now
            sales_init: SalesFollowUpStatus = "new" if snap.official_ticket.sales_lead.is_lead else "not_applicable"
            conn.execute(
                """
                INSERT OR REPLACE INTO cockpit_records (
                    session_id, thread_id, dealership, source_kind, sample_label, model_id, prompt_version,
                    latency_ms, latest_msg_ts, snapshot_json,
                    handover_status, sales_status, internal_notes_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'none', ?, '[]', ?, ?)
                """,
                (
                    SHARED_SAMPLE_SESSION,
                    snap.thread_id,
                    snap.dealership,
                    item.get("source_kind", "saved_benchmark_sample"),
                    item.get("sample_label", "Historical Demo Sample (Not a live ticket)"),
                    item.get("model_id"),
                    item.get("prompt_version"),
                    item.get("latency_ms"),
                    latest_ts,
                    snap.model_dump_json(),
                    sales_init,
                    now,
                    now,
                ),
            )
            inserted += 1
        return inserted

    @async_store_operation
    def init_and_seed(self, *, seed_if_empty: bool = True) -> None:
        with self._lock:
            with self._connection() as conn:
                self._ensure_schema(conn)
                if seed_if_empty:
                    cnt = conn.execute(
                        "SELECT COUNT(*) FROM cockpit_records WHERE session_id = ?",
                        (SHARED_SAMPLE_SESSION,),
                    ).fetchone()[0]
                    if cnt == 0:
                        self._seed_locked(conn)
                conn.commit()

    @async_store_operation
    def claim_commit(self, operation_key: str, payload: dict) -> dict:
        """Durably retain the first payload until a definitive result is known."""
        with self._lock, self._connection() as conn:
            self._ensure_schema(conn)
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT OR IGNORE INTO pending_tool_commits VALUES (?, ?)",
                         (operation_key, json.dumps(payload, sort_keys=True)))
            row = conn.execute("SELECT payload_json FROM pending_tool_commits WHERE operation_key=?",
                               (operation_key,)).fetchone()
            return json.loads(row[0])

    @async_store_operation
    def finish_commit(self, operation_key: str) -> None:
        with self._lock, self._connection() as conn:
            self._ensure_schema(conn)
            conn.execute("DELETE FROM pending_tool_commits WHERE operation_key=?", (operation_key,))

    @async_store_operation
    def session_generation(self, session_id: str) -> int:
        with self._lock, self._connection() as conn:
            self._ensure_schema(conn)
            row = conn.execute("SELECT generation FROM visitor_generations WHERE session_id=?", (session_id,)).fetchone()
            return row[0] if row else 0

    @staticmethod
    def _check_generation(conn, session_id: str, expected_generation: Optional[int]) -> None:
        if expected_generation is not None:
            row = conn.execute("SELECT generation FROM visitor_generations WHERE session_id=?", (session_id,)).fetchone()
            if (row[0] if row else 0) != expected_generation:
                raise SessionResetConflict()

    @async_store_operation
    def reset_session_demo(self, session_id: str) -> int:
        """Reset ONLY the caller visitor's session mutations; never touches shared samples or other visitors."""
        if session_id in (SHARED_SAMPLE_SESSION, LIVE_PROCESS_SESSION):
            raise ValueError("Cannot reset protected system scope.")
        with self._lock:
            with self._connection(prune_visitors=True) as conn:
                self._ensure_schema(conn)
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("""INSERT INTO visitor_generations (session_id,generation) VALUES (?,1)
                    ON CONFLICT(session_id) DO UPDATE SET generation=generation+1, updated_at=CURRENT_TIMESTAMP""", (session_id,))
                conn.execute("DELETE FROM cockpit_workflow_events WHERE session_id = ?", (session_id,))
                conn.execute("DELETE FROM cockpit_records WHERE session_id = ?", (session_id,))
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM cockpit_records WHERE session_id = ?",
                    (SHARED_SAMPLE_SESSION,),
                ).fetchone()[0]
                conn.commit()
                return int(cnt)

    @async_store_operation
    def is_shared_sample_id(self, thread_id: str) -> bool:
        with self._lock:
            with self._connection() as conn:
                self._ensure_schema(conn)
                row = conn.execute(
                    "SELECT 1 FROM cockpit_records WHERE session_id = ? AND thread_id = ?",
                    (SHARED_SAMPLE_SESSION, thread_id),
                ).fetchone()
                return row is not None

    @async_store_operation
    def upsert_snapshot(
        self,
        snapshot: CockpitThreadSnapshot,
        *,
        session_id: str = LIVE_PROCESS_SESSION,
        source_kind: str = "live_process",
        sample_label: Optional[str] = None,
        model_id: Optional[str] = None,
        prompt_version: Optional[str] = None,
        latency_ms: Optional[float] = None,
        expected_generation: Optional[int] = None,
        serialized_snapshot: Optional[str] = None,
    ) -> None:
        latest_ts = snapshot.messages[-1].ts if snapshot.messages else _utc_now()
        now = _utc_now()
        sales_default: SalesFollowUpStatus = "new" if snapshot.official_ticket.sales_lead.is_lead else "not_applicable"
        payload_json = serialized_snapshot if serialized_snapshot is not None else snapshot.model_dump_json()
        prune = session_id not in (SHARED_SAMPLE_SESSION, LIVE_PROCESS_SESSION)
        for attempt in range(3):
            try:
                with self._lock:
                    with self._connection(prune_visitors=prune) as conn:
                        self._ensure_schema(conn)
                        conn.execute("BEGIN IMMEDIATE")
                        self._check_generation(conn, session_id, expected_generation)
                        existing = conn.execute(
                            "SELECT sales_status FROM cockpit_records WHERE session_id = ? AND thread_id = ?",
                            (session_id, snapshot.thread_id),
                        ).fetchone()
                        if existing:
                            sales_status = existing["sales_status"]
                            if snapshot.official_ticket.sales_lead.is_lead and sales_status == "not_applicable":
                                sales_status = "new"
                            conn.execute(
                                """
                                UPDATE cockpit_records
                                SET dealership=?, source_kind=?, sample_label=?, model_id=?, prompt_version=?,
                                    latency_ms=?, latest_msg_ts=?, snapshot_json=?, sales_status=?, updated_at=?
                                WHERE session_id=? AND thread_id=?
                                """,
                                (
                                    snapshot.dealership,
                                    source_kind,
                                    sample_label,
                                    model_id,
                                    prompt_version,
                                    latency_ms,
                                    latest_ts,
                                    payload_json,
                                    sales_status,
                                    now,
                                    session_id,
                                    snapshot.thread_id,
                                ),
                            )
                        else:
                            conn.execute(
                                """
                                INSERT INTO cockpit_records (
                                    session_id, thread_id, dealership, source_kind, sample_label, model_id, prompt_version,
                                    latency_ms, latest_msg_ts, snapshot_json,
                                    handover_status, sales_status, internal_notes_json, created_at, updated_at
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'none', ?, '[]', ?, ?)
                                """,
                                (
                                    session_id,
                                    snapshot.thread_id,
                                    snapshot.dealership,
                                    source_kind,
                                    sample_label,
                                    model_id,
                                    prompt_version,
                                    latency_ms,
                                    latest_ts,
                                    payload_json,
                                    sales_default,
                                    now,
                                    now,
                                ),
                            )
                        conn.commit()
                return
            except sqlite3.OperationalError as exc:
                if attempt < 2 and self._is_transient_lock_error(exc):
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise

    def _ensure_visitor_copy_locked(self, conn: sqlite3.Connection, session_id: str, thread_id: str) -> bool:
        """Copy-on-write clone a shared sample into visitor's session before mutating workflow state."""
        existing = conn.execute(
            "SELECT 1 FROM cockpit_records WHERE session_id = ? AND thread_id = ?",
            (session_id, thread_id),
        ).fetchone()
        if existing:
            return True
        shared = conn.execute(
            "SELECT * FROM cockpit_records WHERE session_id = ? AND thread_id = ?",
            (SHARED_SAMPLE_SESSION, thread_id),
        ).fetchone()
        if not shared:
            return False
        now = _utc_now()
        conn.execute(
            """
            INSERT INTO cockpit_records (
                session_id, thread_id, dealership, source_kind, sample_label, model_id, prompt_version,
                latency_ms, latest_msg_ts, snapshot_json,
                handover_status, assigned_to, handover_note, handover_updated_at,
                sales_status, sales_note, sales_updated_at, internal_notes_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                shared["thread_id"],
                shared["dealership"],
                shared["source_kind"],
                shared["sample_label"],
                shared["model_id"],
                shared["prompt_version"],
                shared["latency_ms"],
                shared["latest_msg_ts"],
                shared["snapshot_json"],
                shared["handover_status"],
                shared["assigned_to"],
                shared["handover_note"],
                shared["handover_updated_at"],
                shared["sales_status"],
                shared["sales_note"],
                shared["sales_updated_at"],
                shared["internal_notes_json"],
                now,
                now,
            ),
        )
        return True

    def _row_to_workflow(self, row: sqlite3.Row) -> CockpitWorkflowState:
        notes_raw = json.loads(row["internal_notes_json"] or "[]")
        return CockpitWorkflowState(
            handover_status=row["handover_status"],
            assigned_to=row["assigned_to"],
            handover_note=row["handover_note"],
            handover_updated_at=row["handover_updated_at"],
            sales_status=row["sales_status"],
            sales_note=row["sales_note"],
            sales_updated_at=row["sales_updated_at"],
            internal_notes=[InternalAdvisorNote.model_validate(n) for n in notes_raw],
        )

    @async_store_operation
    def list_inbox(
        self,
        *,
        session_id: str,
        queue: QueueKey = "all",
        query: str = "",
    ) -> CockpitInboxResponse:
        q_low = query.strip().lower()
        try:
            with self._lock:
                with self._connection(prune_visitors=(session_id != LIVE_PROCESS_SESSION)) as conn:
                    self._ensure_schema(conn)
                    shared_rows = conn.execute(
                        "SELECT * FROM cockpit_records WHERE session_id = ?", (SHARED_SAMPLE_SESSION,)
                    ).fetchall()
                    if session_id == LIVE_PROCESS_SESSION:
                        shared_rows = []
                    visitor_rows = conn.execute(
                        "SELECT * FROM cockpit_records WHERE session_id = ?", (session_id,)
                    ).fetchall()
        except Exception as exc:
            logger.error(
                format_persistence_diagnostic(
                    event="cockpit_retrieval_failed",
                    correlation_id="inbox_query",
                    thread_id="*",
                    stage="inbox_retrieval",
                    error_category=classify_storage_error(exc),
                )
            )
            raise

        merged: dict[str, sqlite3.Row] = {r["thread_id"]: r for r in shared_rows}
        for r in visitor_rows:
            merged[r["thread_id"]] = r  # visitor session shadows shared sample cleanly

        counts: dict[QueueKey, int] = {
            "immediate_attention": 0,
            "waiting_customer": 0,
            "needs_review": 0,
            "confirmed": 0,
            "sales_opportunities": 0,
            "all": 0,
        }
        all_items: list[CockpitInboxItem] = []
        for row in merged.values():
            snap = CockpitThreadSnapshot.model_validate_json(row["snapshot_json"])
            wf = self._row_to_workflow(row)
            item = _to_inbox_item(
                snap=snap,
                wf=wf,
                source_kind=row["source_kind"],
                sample_label=row["sample_label"],
            )
            for k in item.queues:
                counts[k] += 1
            all_items.append(item)

        filtered: list[CockpitInboxItem] = []
        for it in all_items:
            if queue != "all" and queue not in it.queues:
                continue
            if q_low:
                haystack = " ".join(
                    filter(
                        None,
                        [
                            it.thread_id,
                            it.customer_display,
                            it.customer_id,
                            it.vehicle_display,
                            it.vehicle_reg,
                            it.action_summary,
                            it.intent,
                            it.sales_interest,
                        ],
                    )
                ).lower()
                if q_low not in haystack:
                    continue
            filtered.append(it)

        filtered.sort(key=lambda x: (x.priority_rank, x.latest_ts), reverse=False)
        return CockpitInboxResponse(counts=counts, items=filtered)

    def _get_thread(self, thread_id: str, *, session_id: str) -> Optional[CockpitThreadRecord]:
        try:
            with self._lock:
                with self._connection(prune_visitors=(session_id != LIVE_PROCESS_SESSION)) as conn:
                    self._ensure_schema(conn)
                    row = conn.execute(
                        "SELECT * FROM cockpit_records WHERE session_id = ? AND thread_id = ?",
                        (session_id, thread_id),
                    ).fetchone()
                    event_sid = session_id
                    if not row:
                        row = conn.execute(
                            "SELECT * FROM cockpit_records WHERE session_id = ? AND thread_id = ?",
                            (SHARED_SAMPLE_SESSION, thread_id),
                        ).fetchone()
                        event_sid = SHARED_SAMPLE_SESSION
                    if not row:
                        return None
                    ev_rows = conn.execute(
                        "SELECT * FROM cockpit_workflow_events WHERE session_id = ? AND thread_id = ? ORDER BY id DESC",
                        (event_sid, thread_id),
                    ).fetchall()
            snap = CockpitThreadSnapshot.model_validate_json(row["snapshot_json"])
        except Exception as exc:
            logger.error(
                format_persistence_diagnostic(
                    event="cockpit_retrieval_failed",
                    correlation_id="thread_lookup",
                    thread_id=thread_id,
                    stage="thread_retrieval",
                    error_category=classify_storage_error(exc),
                )
            )
            raise
        if snap.booking_outcome.slot_id:
            snap.booking_outcome.requires_revalidation = True
        wf = self._row_to_workflow(row)
        events = [
            WorkflowAuditEvent(
                id=e["id"],
                thread_id=e["thread_id"],
                event_kind=e["event_kind"],
                actor=e["actor"],
                summary=e["summary"],
                details=json.loads(e["details_json"] or "{}"),
                created_at=e["created_at"],
            )
            for e in ev_rows
        ]
        return CockpitThreadRecord(
            source_kind=row["source_kind"],
            sample_label=row["sample_label"],
            model_id=row["model_id"],
            prompt_version=row["prompt_version"],
            latency_ms=row["latency_ms"],
            snapshot=snap,
            workflow=wf,
            workflow_events=events,
        )

    @async_store_operation
    def update_handover(
        self,
        thread_id: str,
        *,
        session_id: str,
        status: HandoverStatus,
        assigned_to: Optional[str],
        note: Optional[str],
        expected_generation: Optional[int] = None,
    ) -> Optional[CockpitThreadRecord]:
        now = _utc_now()
        with self._lock:
            with self._connection(prune_visitors=session_id not in (SHARED_SAMPLE_SESSION, LIVE_PROCESS_SESSION)) as conn:
                self._ensure_schema(conn)
                conn.execute("BEGIN IMMEDIATE")
                self._check_generation(conn, session_id, expected_generation)
                if not self._ensure_visitor_copy_locked(conn, session_id, thread_id):
                    return None
                conn.execute(
                    """
                    UPDATE cockpit_records
                    SET handover_status=?, assigned_to=?, handover_note=?, handover_updated_at=?, updated_at=?
                    WHERE session_id=? AND thread_id=?
                    """,
                    (status, assigned_to, note, now, now, session_id, thread_id),
                )
                conn.execute(
                    """
                    INSERT INTO cockpit_workflow_events (session_id, thread_id, event_kind, actor, summary, details_json, created_at)
                    VALUES (?, ?, 'human_handover', 'Service Advisor', ?, ?, ?)
                    """,
                    (
                        session_id,
                        thread_id,
                        f"Internal handover updated to {status}" + (f" ({assigned_to})" if assigned_to else ""),
                        json.dumps({"status": status, "assigned_to": assigned_to, "note": note or "", "external_alert_sent": False}),
                        now,
                    ),
                )
                conn.commit()
        return self._get_thread(thread_id, session_id=session_id)

    @async_store_operation
    def update_sales(
        self,
        thread_id: str,
        *,
        session_id: str,
        status: SalesFollowUpStatus,
        note: Optional[str],
        expected_generation: Optional[int] = None,
    ) -> Optional[CockpitThreadRecord]:
        now = _utc_now()
        with self._lock:
            with self._connection(prune_visitors=session_id not in (SHARED_SAMPLE_SESSION, LIVE_PROCESS_SESSION)) as conn:
                self._ensure_schema(conn)
                conn.execute("BEGIN IMMEDIATE")
                self._check_generation(conn, session_id, expected_generation)
                if not self._ensure_visitor_copy_locked(conn, session_id, thread_id):
                    return None
                conn.execute(
                    """
                    UPDATE cockpit_records
                    SET sales_status=?, sales_note=?, sales_updated_at=?, updated_at=?
                    WHERE session_id=? AND thread_id=?
                    """,
                    (status, note, now, now, session_id, thread_id),
                )
                conn.execute(
                    """
                    INSERT INTO cockpit_workflow_events (session_id, thread_id, event_kind, actor, summary, details_json, created_at)
                    VALUES (?, ?, 'sales_handover', 'Service Advisor', ?, ?, ?)
                    """,
                    (
                        session_id,
                        thread_id,
                        f"Sales opportunity status updated to {status}",
                        json.dumps({"status": status, "note": note or "", "external_crm_pushed": False}),
                        now,
                    ),
                )
                conn.commit()
        return self._get_thread(thread_id, session_id=session_id)

    @async_store_operation
    def add_note(
        self,
        thread_id: str,
        *,
        session_id: str,
        text: str,
        author: str = "Service Advisor",
        expected_generation: Optional[int] = None,
    ) -> Optional[CockpitThreadRecord]:
        clean = text.strip()
        if not clean:
            return self._get_thread(thread_id, session_id=session_id)
        now = _utc_now()
        note = InternalAdvisorNote(id=uuid.uuid4().hex[:10], author=author, text=clean, created_at=now)
        with self._lock:
            with self._connection(prune_visitors=session_id not in (SHARED_SAMPLE_SESSION, LIVE_PROCESS_SESSION)) as conn:
                self._ensure_schema(conn)
                conn.execute("BEGIN IMMEDIATE")
                self._check_generation(conn, session_id, expected_generation)
                if not self._ensure_visitor_copy_locked(conn, session_id, thread_id):
                    return None
                row = conn.execute(
                    "SELECT internal_notes_json FROM cockpit_records WHERE session_id = ? AND thread_id = ?",
                    (session_id, thread_id),
                ).fetchone()
                notes = json.loads((row["internal_notes_json"] if row else None) or "[]")
                notes.append(note.model_dump())
                if session_id not in (SHARED_SAMPLE_SESSION, LIVE_PROCESS_SESSION):
                    notes = notes[-100:]
                conn.execute(
                    "UPDATE cockpit_records SET internal_notes_json=?, updated_at=? WHERE session_id=? AND thread_id=?",
                    (json.dumps(notes), now, session_id, thread_id),
                )
                conn.execute(
                    """
                    INSERT INTO cockpit_workflow_events (session_id, thread_id, event_kind, actor, summary, details_json, created_at)
                    VALUES (?, ?, 'advisor_note', ?, ?, ?, ?)
                    """,
                    (session_id, thread_id, author, clean[:120], json.dumps({"note_id": note.id}), now),
                )
                conn.commit()
        return self._get_thread(thread_id, session_id=session_id)

    async def get_thread(self, thread_id: str, *, session_id: str):
        return await asyncio.to_thread(self._get_thread, thread_id, session_id=session_id)

"""FastAPI router for Revora Service Advisor Cockpit & Public Live Demo (/api/cockpit/*)."""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
import uuid
import sqlite3
from collections import deque
from datetime import date, datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from agent.cockpit import build_cockpit_snapshot
from agent.conversation import ordered_thread
from agent.cockpit_store import (
    LIVE_PROCESS_SESSION,
    SHARED_SAMPLE_SESSION,
    CockpitInboxResponse,
    CockpitStore,
    CockpitThreadRecord,
    HandoverStatus,
    QueueKey,
    SalesFollowUpStatus,
    CockpitWorkflowState,
    SessionResetConflict,
)
from agent.config import Settings
from agent.context import RequestContext
from agent.llm.capabilities import credential_fingerprint
from agent.models import ActionOutcome, ThreadInput
from agent.pipeline.action_guard import ActionGuardPipeline
from agent.schema_validator import SchemaValidationError
from agent.tools.client import MockToolsClient
from agent.flight_recorder import JsonlExecutionReceiptSink, latest_receipts_by_thread
from agent.llm.budget import AttemptLedger, PUBLIC_BUDGET
from agent.security import advisor_authorized, advisor_login, AdvisorLogin, ADVISOR_COOKIE

router = APIRouter(prefix="/api/cockpit", tags=["cockpit"])

_SESSION_COOKIE = "revora_demo_session"
_VALID_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,48}$")


class HandoverUpdateRequest(BaseModel):
    status: HandoverStatus
    assigned_to: Optional[str] = Field(default=None, max_length=80)
    note: Optional[str] = Field(default=None, max_length=600)


class SalesUpdateRequest(BaseModel):
    status: SalesFollowUpStatus
    note: Optional[str] = Field(default=None, max_length=600)


class NoteCreateRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=600)
    author: str = Field(default="Service Advisor", max_length=60)


class SimulatorMessageItem(BaseModel):
    sender: Literal["customer", "dealer"] = "customer"
    channel: Literal["whatsapp", "sms"] = "whatsapp"
    type: Literal["text", "voice_note_transcript", "forwarded"] = "text"
    phone: str = "+919845011223"
    text: str = Field(..., min_length=1, max_length=800)


class SimulatorRequest(BaseModel):
    thread_id: Optional[str] = Field(default=None, max_length=64)
    scenario_id: Optional[str] = Field(default=None, max_length=64)
    dealership: str = Field(default="Sharma Motors Service, Bengaluru", max_length=120)
    now: str = Field(default="2027-01-15T10:30:00+05:30", max_length=40)
    messages: list[SimulatorMessageItem] = Field(..., min_length=1, max_length=10)


class AvailabilityDaySlot(BaseModel):
    slot_id: str
    date: str
    window: str
    available: bool
    remaining: int


class AvailabilityResponse(BaseModel):
    anchor_date: str
    available_at_lookup_only: bool = True
    reserved: bool = False
    tool_unavailable: bool = False
    reason: Optional[str] = None
    slots: list[AvailabilityDaySlot] = Field(default_factory=list)
    closed_or_missing_dates: list[str] = Field(default_factory=list)


class CockpitMetaResponse(BaseModel):
    dealership: str
    calendar_window_start: str = "2027-01-12"
    calendar_window_end: str = "2027-01-25"
    model_configured: bool
    provider: str
    model: str
    quota_breaker_open: bool
    quota_breaker_reason: Optional[str] = None
    demo_mode_notice: str
    session_isolated: bool = True


def _get_store(request: Request) -> CockpitStore:
    store: Optional[CockpitStore] = getattr(request.app.state, "store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Cockpit persistence store is not initialized.")
    return store


def _resolve_visitor_session(request: Request, response: Response) -> str:
    """Resolve an isolated opaque session ID from HttpOnly cookie (minted automatically if absent)."""
    if advisor_authorized(request):
        return LIVE_PROCESS_SESSION
    raw = request.cookies.get(_SESSION_COOKIE) or ""
    if _VALID_SESSION_RE.match(raw) and raw not in (SHARED_SAMPLE_SESSION, LIVE_PROCESS_SESSION):
        return raw
    new_sid = f"vis_{uuid.uuid4().hex[:24]}"
    response.set_cookie(
        key=_SESSION_COOKIE,
        value=new_sid,
        httponly=True,
        samesite="lax",
        path="/",
        max_age=86400 * 7,
        secure=request.app.state.settings.is_public_mode,
    )
    return new_sid


@router.post("/advisor/login")
async def login_advisor(request: Request, response: Response, body: AdvisorLogin):
    return advisor_login(request, response, body)


@router.post("/advisor/logout")
async def logout_advisor(response: Response):
    response.delete_cookie(ADVISOR_COOKIE, path="/")
    return {"authorized": False}


@router.get("/meta", response_model=CockpitMetaResponse)
async def cockpit_meta(request: Request, response: Response) -> CockpitMetaResponse:
    _resolve_visitor_session(request, response)
    cfg: Settings = request.app.state.settings
    extractor = getattr(request.app.state.pipeline, "_extractor", None)
    breaker_reason: Optional[str] = None
    resilient = getattr(extractor, "_client", None)
    breaker = getattr(resilient, "_quota_breaker", None)
    if breaker is not None and cfg.llm_api_key:
        scope = credential_fingerprint(cfg.llm_api_key)
        breaker_reason = breaker.check(cfg.llm_provider, cfg.llm_model, credential_scope=scope)

    return CockpitMetaResponse(
        dealership="Sharma Motors Service, Bengaluru",
        model_configured=bool(cfg.llm_provider == "stub" or cfg.llm_provider == "ollama" or cfg.llm_api_key.strip()),
        provider=cfg.llm_provider,
        model=cfg.llm_model,
        quota_breaker_open=breaker_reason is not None,
        quota_breaker_reason="Daily AI quota reached; preserving requests via Safe Mode." if breaker_reason else None,
        demo_mode_notice="Synthetic dealership timeline. Visitor records are private to the workspace; live runs share mock workshop capacity. Use mock details only, never real personal or financial information.",
        session_isolated=True,
    )


@router.get("/inbox", response_model=CockpitInboxResponse)
async def cockpit_inbox(
    request: Request,
    response: Response,
    queue: QueueKey = Query(default="all"),
    q: str = Query(default="", max_length=120),
) -> CockpitInboxResponse:
    sid = _resolve_visitor_session(request, response)
    store = _get_store(request)
    return await store.list_inbox(session_id=sid, queue=queue, query=q)


@router.get("/threads/{thread_id}", response_model=CockpitThreadRecord)
async def cockpit_thread(request: Request, response: Response, thread_id: str) -> CockpitThreadRecord:
    sid = _resolve_visitor_session(request, response)
    store = _get_store(request)
    rec = await store.get_thread(thread_id, session_id=sid)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Thread {thread_id!r} not found in cockpit store.")
    return rec


@router.post("/threads/{thread_id}/handover", response_model=CockpitThreadRecord)
async def cockpit_handover(
    request: Request,
    response: Response,
    thread_id: str,
    body: HandoverUpdateRequest,
) -> CockpitThreadRecord:
    sid = _resolve_visitor_session(request, response)
    store = _get_store(request)
    generation = await store.session_generation(sid)
    rec = await store.update_handover(
        thread_id,
        session_id=sid,
        status=body.status,
        assigned_to=body.assigned_to.strip() if body.assigned_to else None,
        note=body.note.strip() if body.note else None,
        expected_generation=generation,
    )
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Thread {thread_id!r} not found.")
    return rec


@router.post("/threads/{thread_id}/sales", response_model=CockpitThreadRecord)
async def cockpit_sales_update(
    request: Request,
    response: Response,
    thread_id: str,
    body: SalesUpdateRequest,
) -> CockpitThreadRecord:
    sid = _resolve_visitor_session(request, response)
    store = _get_store(request)
    generation = await store.session_generation(sid)
    rec = await store.update_sales(
        thread_id,
        session_id=sid,
        status=body.status,
        note=body.note.strip() if body.note else None,
        expected_generation=generation,
    )
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Thread {thread_id!r} not found.")
    return rec


@router.post("/threads/{thread_id}/notes", response_model=CockpitThreadRecord)
async def cockpit_add_note(
    request: Request,
    response: Response,
    thread_id: str,
    body: NoteCreateRequest,
) -> CockpitThreadRecord:
    sid = _resolve_visitor_session(request, response)
    store = _get_store(request)
    generation = await store.session_generation(sid)
    rec = await store.add_note(thread_id, session_id=sid, text=body.text, author=body.author, expected_generation=generation)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Thread {thread_id!r} not found.")
    return rec


@router.get("/availability", response_model=AvailabilityResponse)
async def cockpit_availability(
    request: Request,
    anchor_date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
) -> AvailabilityResponse:
    """Bounded read-only lookup of actual nearby workshop slots (never books or caches stale availability)."""
    try:
        base_d = date.fromisoformat(anchor_date)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid anchor_date format; expected YYYY-MM-DD.") from exc

    if not 1900 <= base_d.year <= 9998:
        raise HTTPException(status_code=422, detail="Availability date year must be between 1900 and 9998.")

    cfg: Settings = request.app.state.settings
    tools: MockToolsClient = request.app.state.tools
    ctx = RequestContext(
        thread_id=f"AVAIL_{anchor_date}",
        dealership="Sharma Motors Service, Bengaluru",
        deadline_s=min(25.0, cfg.request_deadline_s),
        commit_reserve_s=2.0,
    )

    candidate_dates = [(base_d + timedelta(days=offset)).isoformat() for offset in range(0, 4)]

    async def _lookup_day(d_str: str):
        if ctx.remaining_s() <= 1.5:
            return d_str, None
        return d_str, await tools.slot_availability(ctx, date_str=d_str, window=None)

    day_results = await asyncio.gather(*(_lookup_day(d_str) for d_str in candidate_dates))
    open_slots: list[AvailabilityDaySlot] = []
    closed_or_missing: list[str] = []
    unavailable_errors = 0

    for d_str, res in day_results:
        if res is None or res.outcome == ActionOutcome.TEMPORARILY_UNAVAILABLE:
            unavailable_errors += 1
            continue
        if res.outcome == ActionOutcome.DEFINITIVELY_REJECTED:
            closed_or_missing.append(d_str)
            continue
        for s in res.slots:
            if s.available and s.remaining > 0:
                open_slots.append(
                    AvailabilityDaySlot(
                        slot_id=s.slot_id,
                        date=s.date,
                        window=s.window,
                        available=s.available,
                        remaining=s.remaining,
                    )
                )

    if unavailable_errors > 0 and not open_slots:
        return AvailabilityResponse(
            anchor_date=anchor_date,
            tool_unavailable=True,
            reason="Workshop slot service temporarily unavailable; try again in a few seconds.",
            slots=[],
            closed_or_missing_dates=closed_or_missing,
        )

    return AvailabilityResponse(
        anchor_date=anchor_date,
        tool_unavailable=unavailable_errors > 0,
        reason="Partial availability check (some dates timed out)." if unavailable_errors > 0 else None,
        slots=open_slots,
        closed_or_missing_dates=closed_or_missing,
    )


def _enforce_public_sim_limits(request: Request, sid: str, payload_sig: str) -> None:
    """Enforce server-side global daily LLM budget, global RPM, per-session hourly cap, and cooldown."""
    cfg: Settings = request.app.state.settings
    now_mono = time.monotonic()

    # Cooldown against rapid distinct submissions from same visitor session
    session_last: dict[str, tuple[float, str]] = getattr(request.app.state, "sim_session_last", {})
    prev_ts, prev_sig = session_last.get(sid, (0.0, ""))
    if (now_mono - prev_ts) < cfg.cockpit_sim_min_interval_s and payload_sig != prev_sig:
        raise HTTPException(
            status_code=429,
            detail="Please wait a moment before submitting another new demo conversation.",
        )

    # Global 60s sliding-window RPM protection across all public visitors (protects AI quota)
    global_hits: deque[float] = getattr(request.app.state, "sim_global_hits", deque())
    while global_hits and (now_mono - global_hits[0]) >= 60.0:
        global_hits.popleft()
    if cfg.cockpit_sim_global_rpm > 0 and len(global_hits) >= cfg.cockpit_sim_global_rpm:
        raise HTTPException(
            status_code=429,
            detail="Public live simulator is busy protecting AI quota. Please inspect saved demos or retry in a minute.",
        )

    # Per-session 1h budget
    session_hits_map: dict[str, deque[float]] = getattr(request.app.state, "sim_session_hits", {})
    for old_sid, hits in list(session_hits_map.items()):
        if not hits or now_mono - hits[-1] >= 3600:
            session_hits_map.pop(old_sid, None)
            session_last.pop(old_sid, None)
    s_hits = session_hits_map.setdefault(sid, deque())
    while s_hits and (now_mono - s_hits[0]) >= 3600.0:
        s_hits.popleft()
    if cfg.cockpit_sim_session_hourly_limit > 0 and len(s_hits) >= cfg.cockpit_sim_session_hourly_limit:
        raise HTTPException(
            status_code=429,
            detail="Hourly demo simulation cap reached for this session. Preloaded sample scenarios remain available.",
        )

    global_hits.append(now_mono)
    s_hits.append(now_mono)
    session_last[sid] = (now_mono, payload_sig)
    request.app.state.sim_global_hits = global_hits
    request.app.state.sim_session_hits = session_hits_map
    request.app.state.sim_session_last = session_last


@router.post("/simulate", response_model=CockpitThreadRecord)
async def cockpit_simulate(request: Request, response: Response, body: SimulatorRequest) -> CockpitThreadRecord:
    """Execute a live demo thread against the real Revora backend with strict quota & session isolation."""
    sid = _resolve_visitor_session(request, response)
    cfg: Settings = request.app.state.settings
    store = _get_store(request)
    started_at = getattr(request.state, "started_at", time.monotonic())
    remaining_s = max(0.001, cfg.request_deadline_s - (time.monotonic() - started_at))
    try:
        async with asyncio.timeout(remaining_s):
            return await _execute_simulate(request, response, body, sid=sid, cfg=cfg, store=store, started_at=started_at)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Simulator request deadline exceeded.") from exc


async def _execute_simulate(
    request: Request,
    response: Response,
    body: SimulatorRequest,
    *,
    sid: str,
    cfg: Settings,
    store: CockpitStore,
    started_at: float,
) -> CockpitThreadRecord:

    if len(body.messages) > cfg.cockpit_sim_max_messages:
        raise HTTPException(
            status_code=422,
            detail=f"At most {cfg.cockpit_sim_max_messages} messages allowed per demo submission.",
        )
    total_chars = sum(len(m.text) for m in body.messages)
    if total_chars > cfg.cockpit_sim_max_chars:
        raise HTTPException(
            status_code=422,
            detail=f"Total conversation length ({total_chars} chars) exceeds demo cap ({cfg.cockpit_sim_max_chars} chars).",
        )
    generation = await store.session_generation(sid)

    payload_sig = hashlib.sha256(body.model_dump_json().encode("utf-8")).hexdigest()[:12]
    _enforce_public_sim_limits(request, sid, payload_sig)

    tid = (body.thread_id or "").strip()
    if not tid or await store.is_shared_sample_id(tid):
        prefix = f"SIM_{(body.scenario_id or 'CUSTOM').upper()[:12]}"
        tid = f"{prefix}_{payload_sig[:6]}"
    # Namespace internal execution key per visitor session so concurrent visitors never collide on mock-tools
    scoped_tid = f"{tid}__{sid}__g{generation}"

    try:
        anchor_dt = datetime.fromisoformat(body.now)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid 'now' ISO timestamp.") from exc
    if anchor_dt.tzinfo is None or not 1900 <= anchor_dt.year <= 9998:
        raise HTTPException(422, "Simulator timestamp requires a timezone and a year between 1900 and 9998.")

    raw_thread = {
        "thread_id": scoped_tid,
        "dealership": body.dealership,
        "now": body.now,
        "messages": [
            {
                "id": f"m{i+1}",
                "channel": m.channel,
                "sender": m.sender,
                "phone": m.phone,
                "ts": (anchor_dt - timedelta(minutes=(len(body.messages) - i) * 3)).isoformat(),
                "type": m.type,
                "text": m.text.strip(),
            }
            for i, m in enumerate(body.messages)
        ],
    }

    sem: Optional[asyncio.Semaphore] = getattr(request.app.state, "sim_semaphore", None)
    if sem is None:
        sem = asyncio.Semaphore(max(1, cfg.cockpit_sim_max_concurrent))
        request.app.state.sim_semaphore = sem

    if sem.locked():
        raise HTTPException(
            status_code=429,
            detail="Live simulator is currently processing other requests. Please retry shortly.",
        )

    pipeline: ActionGuardPipeline = request.app.state.pipeline
    t0 = time.perf_counter()
    async with sem:
        try:
            artifacts = await pipeline.process_thread(raw_thread, started_at=request.state.started_at)
        except SchemaValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    th_obj = ordered_thread(raw_thread)
    snap = build_cockpit_snapshot(th_obj, artifacts)
    prompt_ver = f"{cfg.prompt_strategy}"
    try:
        async with asyncio.timeout(max(0.001, cfg.request_deadline_s - (time.monotonic() - request.state.started_at))):
            await store.upsert_snapshot(
                snap, session_id=sid, source_kind="live_simulator", sample_label="Live Simulator Run",
                model_id=cfg.llm_model, prompt_version=prompt_ver, latency_ms=latency_ms,
                expected_generation=generation,
            )
            rec = await store.get_thread(scoped_tid, session_id=sid)
    except SessionResetConflict:
        raise HTTPException(409, "This run finished after the demo was reset and was not saved. Any workshop action may still have completed.")
    except (TimeoutError, OSError, sqlite3.Error):
        return CockpitThreadRecord(snapshot=snap, workflow=CockpitWorkflowState(), source_kind="live_simulator",
            sample_label="Live run; cockpit persistence unconfirmed", model_id=cfg.llm_model,
            prompt_version=prompt_ver, latency_ms=latency_ms)
    assert rec is not None
    return rec


@router.post("/reset-demo")
async def cockpit_reset_demo(request: Request, response: Response) -> dict[str, int | bool]:
    """Reset ONLY the current visitor's isolated session overlay back to read-only shared samples."""
    sid = _resolve_visitor_session(request, response)
    if sid == LIVE_PROCESS_SESSION:
        raise HTTPException(403, "Advisor workspace cannot be reset through the public demo endpoint.")
    store = _get_store(request)
    count = await store.reset_session_demo(sid)
    return {"seeded_count": count, "session_reset_only": True}


@router.get("/receipts")
async def cockpit_execution_receipts(request: Request):
    """Advisor-only retrieval of durable run-scoped execution receipts (separate from UI retention)."""
    if not advisor_authorized(request):
        raise HTTPException(403, "Advisor authentication required for execution receipts.")
    sink = getattr(request.app.state, "receipt_sink", None)
    if isinstance(sink, JsonlExecutionReceiptSink):
        by_thread = await asyncio.to_thread(latest_receipts_by_thread, sink.path)
        return {"count": len(by_thread), "items": by_thread}
    return {"count": 0, "items": {}}


@router.get("/attempts")
async def cockpit_provider_attempts(request: Request):
    """Advisor-only retrieval of durable per-attempt provider lifecycle records."""
    if not advisor_authorized(request):
        raise HTTPException(403, "Advisor authentication required for attempt ledger.")
    scope = PUBLIC_BUDGET.get()
    ledger = scope[0] if scope else getattr(request.app.state, "attempt_ledger", None)
    if isinstance(ledger, AttemptLedger):
        rows = await asyncio.to_thread(ledger.list_attempts)
        return {"count": len(rows), "items": rows}
    return {"count": 0, "items": []}

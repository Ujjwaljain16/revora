"""Revora FastAPI entrypoint."""
from __future__ import annotations

import asyncio
import time
import logging
import uuid
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path, PureWindowsPath
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from agent.cockpit import build_cockpit_snapshot
from agent.conversation import ordered_thread
from agent.cockpit_routes import router as cockpit_router
from agent.cockpit_store import LIVE_PROCESS_SESSION, CockpitStore, SessionResetConflict
from agent.security import secure_equal
from agent.config import Settings
from agent.flight_recorder import (
    JsonlExecutionReceiptSink,
    NullTraceSink,
    TraceSink,
    classify_storage_error,
    format_persistence_diagnostic,
)
from agent.llm.extractor import LLMSemanticExtractor
from agent.llm.providers import ResilientLLMClient, build_llm_provider
from agent.models import TicketOutput
from agent.pipeline.action_guard import ActionGuardPipeline
from agent.pipeline.coordinator import SingleFlightCoordinator
from agent.pipeline.extractor import DeterministicStubExtractor, SemanticExtractor
from agent.schema_validator import OfficialSchemaValidator, SchemaValidationError
from agent.tools.client import MockToolsClient
from agent.llm.budget import (
    AttemptLedger,
    PublicInferenceBudget,
    attempt_ledger_scope,
    public_budget_scope,
)

_STATIC_APP_DIR = Path(__file__).resolve().parent / "static" / "app"
logger = logging.getLogger(__name__)


def build_semantic_extractor(settings: Settings, http_client: httpx.AsyncClient) -> SemanticExtractor:
    """Build configured SemanticExtractor strictly.

    The M1 stub is used ONLY when LLM_PROVIDER is explicitly set to 'stub'.
    Missing credentials or unsupported providers raise LLMProviderError (never silent stub fallback).
    """
    if settings.llm_provider.strip().lower() == "stub":
        return DeterministicStubExtractor()
    provider = build_llm_provider(settings, http_client)
    resilient = ResilientLLMClient(provider, settings)
    return LLMSemanticExtractor(resilient, settings)


def create_app(
    *,
    settings: Settings | None = None,
    extractor: SemanticExtractor | None = None,
    trace_sink: TraceSink | None = None,
    http_client: httpx.AsyncClient | None = None,
    cockpit_store: CockpitStore | None = None,
) -> FastAPI:
    cfg = settings or Settings()
    cfg.validate_deployment()
    validator = OfficialSchemaValidator(cfg.schema_dir)
    coordinator = SingleFlightCoordinator()
    receipts_path = cfg.execution_receipts_path or (
        str(Path(cfg.cockpit_db_path).with_suffix(".receipts.jsonl")) if cfg.cockpit_db_path != ":memory:" else None
    )
    active_sink: TraceSink = trace_sink or (JsonlExecutionReceiptSink(receipts_path) if receipts_path else NullTraceSink())
    store = cockpit_store or CockpitStore(cfg.cockpit_db_path)
    attempts_path = cfg.attempt_ledger_db_path or (
        str(Path(cfg.cockpit_db_path).with_suffix(".attempts.db")) if cfg.cockpit_db_path != ":memory:" else None
    )
    eval_attempt_ledger = AttemptLedger(attempts_path) if attempts_path else None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        owns_client = http_client is None
        client = http_client or httpx.AsyncClient()
        active_extractor = extractor or build_semantic_extractor(cfg, client)
        tools = MockToolsClient(client, cfg, operation_store=store)
        await store.init_and_seed(seed_if_empty=cfg.cockpit_seed_samples)
        app.state.settings = cfg
        app.state.tools = tools
        app.state.store = store
        app.state.receipt_sink = active_sink
        app.state.attempt_ledger = budget if cfg.is_public_mode else eval_attempt_ledger
        app.state.pipeline = ActionGuardPipeline(
            settings=cfg,
            tools=tools,
            extractor=active_extractor,
            validator=validator,
            coordinator=coordinator,
            trace_sink=active_sink,
        )
        try:
            yield
        finally:
            if owns_client:
                await client.aclose()

    app = FastAPI(title="Revora Service Desk Agent", version="0.4.0-m6", lifespan=lifespan)
    app.include_router(cockpit_router)

    @app.exception_handler(SessionResetConflict)
    async def session_reset_conflict(request: Request, exc: SessionResetConflict):
        return JSONResponse({"detail": "This workspace was reset before the change was saved. Refresh and try again."}, status_code=409)

    budget = PublicInferenceBudget(cfg.public_budget_db_path, cfg.cockpit_sim_global_daily_llm_cap,
                                   cfg.cockpit_sim_reviewer_reserve_calls)
    public_mutations: deque[float] = deque()

    @app.middleware("http")
    async def ingress(request: Request, call_next):
        request.state.started_at = time.monotonic()
        if cfg.is_public_mode and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            # Bound actual streamed bytes before FastAPI/Pydantic parses the body.
            chunks, size = [], 0
            try:
                async with asyncio.timeout(cfg.request_deadline_s):
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > 65536:
                            return JSONResponse({"detail": "Public request body exceeds 64 KiB."}, status_code=413)
                        chunks.append(chunk)
            except TimeoutError:
                return JSONResponse({"detail": "Request body deadline exceeded."}, status_code=408)
            request._body = b"".join(chunks)
            if request.url.path.startswith("/api/cockpit/"):
                now = time.monotonic()
                while public_mutations and now - public_mutations[0] >= 60:
                    public_mutations.popleft()
                if len(public_mutations) >= 60:
                    return JSONResponse({"detail": "Public workspace is busy; retry in a minute."}, status_code=429)
                public_mutations.append(now)
        reviewer = bool(cfg.reviewer_demo_token and secure_equal(
            request.headers.get("X-Revora-Reviewer-Token", ""), cfg.reviewer_demo_token))
        if cfg.is_public_mode:
            with public_budget_scope(budget, reviewer):
                try:
                    async with asyncio.timeout(max(.001, cfg.request_deadline_s - (time.monotonic() - request.state.started_at))):
                        response = await call_next(request)
                except TimeoutError:
                    return JSONResponse({"detail": "Processing deadline exceeded. A workshop action may already exist; review before retrying."}, status_code=504)
                response.headers["X-Content-Type-Options"] = "nosniff"
                response.headers["X-Frame-Options"] = "DENY"
                response.headers["Referrer-Policy"] = "same-origin"
                return response
        if eval_attempt_ledger is not None:
            with attempt_ledger_scope(eval_attempt_ledger):
                return await call_next(request)
        return await call_next(request)

    assets_dir = _STATIC_APP_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa-assets")
        # Retain /app/assets alias for backwards compatibility
        app.mount("/app/assets", StaticFiles(directory=str(assets_dir)), name="cockpit-assets-alias")

    screenshots_dir = _STATIC_APP_DIR / "screenshots"
    if screenshots_dir.exists():
        app.mount("/screenshots", StaticFiles(directory=str(screenshots_dir)), name="landing-screenshots")

    def _spa_index_response() -> Any:
        index_file = _STATIC_APP_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file))
        return HTMLResponse(
            "<!doctype html><html><body><h2>Revora UI bundle not built</h2><p>Run <code>npm --prefix frontend run build</code>.</p></body></html>",
            status_code=200,
        )

    @app.get("/favicon.svg")
    async def favicon_svg() -> Any:
        fav = _STATIC_APP_DIR / "favicon.svg"
        if fav.is_file():
            return FileResponse(str(fav), media_type="image/svg+xml")
        raise HTTPException(status_code=404, detail="Favicon not found.")

    @app.get("/social-preview.svg")
    async def social_preview_svg() -> Any:
        img = _STATIC_APP_DIR / "social-preview.svg"
        if img.is_file():
            return FileResponse(str(img), media_type="image/svg+xml")
        raise HTTPException(status_code=404, detail="Preview not found.")

    @app.get("/")
    @app.get("/app")
    @app.get("/app/{full_path:path}")
    async def serve_spa(full_path: str = "") -> Any:
        if full_path:
            if "\\" in full_path or PureWindowsPath(full_path).drive or ".." in full_path.split("/"):
                raise HTTPException(404, "Asset not found.")
            target = _STATIC_APP_DIR / full_path
            if target.resolve().is_relative_to(_STATIC_APP_DIR.resolve()) and target.is_file():
                return FileResponse(str(target))
        return _spa_index_response()

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "provider": cfg.llm_provider,
            "model": cfg.llm_model,
            "prompt_strategy": cfg.prompt_strategy,
            "deployment_mode": "public_demo" if cfg.is_public_mode else "evaluation",
            "public_daily_attempt_cap": str(cfg.cockpit_sim_global_daily_llm_cap),
            "advisor_auth_configured": str(bool(cfg.advisor_auth_token)).lower(),
        }

    @app.post("/process", response_model=TicketOutput)
    async def process_thread(request: Request) -> JSONResponse:
        if cfg.is_public_mode:
            token_hdr = request.headers.get("X-Revora-Eval-Token", "")
            auth_hdr = request.headers.get("Authorization", "")
            bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
            supplied = token_hdr or bearer
            authorized = bool(cfg.process_auth_token and supplied and secure_equal(supplied, cfg.process_auth_token))
            if not authorized:
                raise HTTPException(
                    status_code=403,
                    detail="Direct /process endpoint is disabled for anonymous traffic in public demo mode; use / or /app.",
                )

        try:
            payload: Any = await asyncio.wait_for(request.json(), timeout=max(0.001,
                cfg.request_deadline_s - (time.monotonic() - request.state.started_at)))
        except TimeoutError as exc:
            raise HTTPException(408, "Request body exceeded the processing deadline; no acknowledgement is available.") from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {exc}") from exc

        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="Thread payload must be a JSON object.")

        pipeline: ActionGuardPipeline = request.app.state.pipeline
        trace_id = uuid.uuid4().hex[:12]
        thread_id_str = str(payload.get("thread_id", ""))
        t0 = time.perf_counter()
        try:
            artifacts = await pipeline.process_thread(payload, trace_id=trace_id, started_at=request.state.started_at)
        except SchemaValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # Persist cockpit snapshot cleanly without altering TicketOutput or blocking evaluator semantics
        persisted = False
        persist_stage = "snapshot_build"
        try:
            th_obj = ordered_thread(payload)
            snap = build_cockpit_snapshot(th_obj, artifacts)
            persist_stage = "snapshot_serialize"
            serialized_snap = snap.model_dump_json()
            persist_stage = "snapshot_persist"
            async with asyncio.timeout(max(0.001, cfg.request_deadline_s - (time.monotonic() - request.state.started_at))):
                await request.app.state.store.upsert_snapshot(
                    snap, session_id=LIVE_PROCESS_SESSION, source_kind="live_process", sample_label=None,
                    model_id=cfg.llm_model, prompt_version=cfg.prompt_strategy, latency_ms=latency_ms,
                    serialized_snapshot=serialized_snap,
                )
            persisted = True
        except Exception as exc:
            # The ticket may already exist. Preserve its acknowledgement, but never
            # silently pretend that the advisor record/trace was durably stored.
            logger.error(
                format_persistence_diagnostic(
                    event="cockpit_snapshot_persistence_failed",
                    correlation_id=trace_id,
                    thread_id=thread_id_str,
                    stage=persist_stage,
                    error_category=classify_storage_error(exc),
                )
            )

        return JSONResponse(
            content=artifacts.ticket.model_dump(mode="json"),
            headers={
                "X-Revora-Trace-Persisted": str(persisted).lower(),
                "X-Revora-Receipt-Persisted": str(bool(artifacts.receipt_persisted)).lower(),
                "X-Revora-Correlation-Id": trace_id,
            },
        )

    return app


app = create_app()

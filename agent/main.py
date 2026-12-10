"""Revora FastAPI entrypoint."""
from __future__ import annotations

import hmac
import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from agent.cockpit import build_cockpit_snapshot
from agent.cockpit_routes import router as cockpit_router
from agent.cockpit_store import LIVE_PROCESS_SESSION, CockpitStore
from agent.config import Settings
from agent.flight_recorder import NullTraceSink, TraceSink
from agent.llm.extractor import LLMSemanticExtractor
from agent.llm.providers import ResilientLLMClient, build_llm_provider
from agent.models import ThreadInput, TicketOutput
from agent.pipeline.action_guard import ActionGuardPipeline
from agent.pipeline.coordinator import SingleFlightCoordinator
from agent.pipeline.extractor import DeterministicStubExtractor, SemanticExtractor
from agent.schema_validator import OfficialSchemaValidator, SchemaValidationError
from agent.tools.client import MockToolsClient
from agent.llm.budget import PublicInferenceBudget, public_budget_scope

_STATIC_APP_DIR = Path(__file__).resolve().parent / "static" / "app"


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
    active_sink = trace_sink or NullTraceSink()
    store = cockpit_store or CockpitStore(cfg.cockpit_db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        owns_client = http_client is None
        client = http_client or httpx.AsyncClient()
        active_extractor = extractor or build_semantic_extractor(cfg, client)
        tools = MockToolsClient(client, cfg)
        await store.init_and_seed(seed_if_empty=cfg.cockpit_seed_samples)
        app.state.settings = cfg
        app.state.tools = tools
        app.state.store = store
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

    budget = PublicInferenceBudget(cfg.public_budget_db_path, cfg.cockpit_sim_global_daily_llm_cap,
                                   cfg.cockpit_sim_reviewer_reserve_calls)

    @app.middleware("http")
    async def ingress(request: Request, call_next):
        request.state.started_at = time.monotonic()
        reviewer = bool(cfg.reviewer_demo_token and hmac.compare_digest(
            request.headers.get("X-Revora-Reviewer-Token", ""), cfg.reviewer_demo_token))
        if cfg.is_public_mode:
            with public_budget_scope(budget, reviewer):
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
            target = _STATIC_APP_DIR / full_path
            if target.is_file() and target.resolve().is_relative_to(_STATIC_APP_DIR.resolve()):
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
            authorized = bool(cfg.process_auth_token and supplied and hmac.compare_digest(supplied, cfg.process_auth_token))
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
        t0 = time.perf_counter()
        try:
            artifacts = await pipeline.process_thread(payload, started_at=request.state.started_at)
        except SchemaValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # Persist cockpit snapshot cleanly without altering TicketOutput or blocking evaluator semantics
        try:
            th_obj = ThreadInput.model_validate(payload)
            snap = build_cockpit_snapshot(th_obj, artifacts)
            async with asyncio.timeout(max(0.001, cfg.request_deadline_s - (time.monotonic() - request.state.started_at))):
                await request.app.state.store.upsert_snapshot(
                    snap, session_id=LIVE_PROCESS_SESSION, source_kind="live_process", sample_label=None,
                    model_id=cfg.llm_model, prompt_version=cfg.prompt_strategy, latency_ms=latency_ms,
                )
        except Exception:
            pass

        return JSONResponse(content=artifacts.ticket.model_dump(mode="json"))

    return app


app = create_app()

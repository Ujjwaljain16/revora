"""Revora FastAPI entrypoint."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from agent.config import Settings
from agent.flight_recorder import NullTraceSink, TraceSink
from agent.llm.extractor import LLMSemanticExtractor
from agent.llm.providers import ResilientLLMClient, build_llm_provider
from agent.models import TicketOutput
from agent.pipeline.action_guard import ActionGuardPipeline
from agent.pipeline.coordinator import SingleFlightCoordinator
from agent.pipeline.extractor import DeterministicStubExtractor, SemanticExtractor
from agent.schema_validator import OfficialSchemaValidator, SchemaValidationError
from agent.tools.client import MockToolsClient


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
) -> FastAPI:
    cfg = settings or Settings()
    validator = OfficialSchemaValidator(cfg.schema_dir)
    coordinator = SingleFlightCoordinator()
    active_sink = trace_sink or NullTraceSink()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        owns_client = http_client is None
        client = http_client or httpx.AsyncClient()
        active_extractor = extractor or build_semantic_extractor(cfg, client)
        tools = MockToolsClient(client, cfg)
        app.state.settings = cfg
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

    app = FastAPI(title="Revora Service Desk Agent", version="0.2.0-m2", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "provider": cfg.llm_provider,
            "model": cfg.llm_model,
            "prompt_strategy": cfg.prompt_strategy,
        }

    @app.post("/process", response_model=TicketOutput)
    async def process_thread(request: Request) -> JSONResponse:
        try:
            payload: Any = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {exc}") from exc

        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="Thread payload must be a JSON object.")

        pipeline: ActionGuardPipeline = request.app.state.pipeline
        try:
            artifacts = await pipeline.process_thread(payload)
        except SchemaValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return JSONResponse(content=artifacts.ticket.model_dump(mode="json"))

    return app


app = create_app()

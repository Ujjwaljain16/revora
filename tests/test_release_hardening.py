import asyncio
import sqlite3
import time
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.config import Settings
from agent.context import RequestContext
from agent.llm.budget import PublicInferenceBudget, public_budget_scope, provider_post
from agent.llm.providers import GeminiProvider, ResilientLLMClient
from agent.llm.types import LLMProviderError
from agent.models import SemanticProposal
from agent.models import ActionOutcome, TicketCreationAck
from agent.tools.client import CreateTicketResult
from agent.main import create_app
from test_audit_regressions import ProposalExtractor, thread
from test_cockpit_api_and_store import _build_test_client, mock_appmod


def test_persistent_budget_atomic_concurrent_sessions_restart_and_reset(tmp_path):
    day = ["2026-12-10"]
    path = tmp_path / "budget.db"
    def attempt(_):
        try:
            PublicInferenceBudget(path, 1, day_fn=lambda: day[0]).consume()
            return True
        except LLMProviderError:
            return False
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(attempt, range(16))) == 1
    assert attempt(0) is False  # new object shares persisted ledger, including after process restart
    day[0] = "2026-12-11"
    assert attempt(0) is True


def test_reviewer_reserve_does_not_increase_total_budget(tmp_path):
    ledger = PublicInferenceBudget(tmp_path / "budget.db", 3, 1)
    ledger.consume(); ledger.consume()
    with pytest.raises(LLMProviderError): ledger.consume()
    ledger.consume(reviewer=True)
    with pytest.raises(LLMProviderError): ledger.consume(reviewer=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["503", "timeout", "application"])
async def test_provider_boundary_consumes_before_failures_and_retries(tmp_path, failure):
    calls = []
    def handler(request):
        calls.append(request)
        if failure == "timeout": raise httpx.ReadTimeout("offline timeout")
        if failure == "application": raise RuntimeError("offline application failure")
        return httpx.Response(503, json={"error":"unavailable"})
    ledger = PublicInferenceBudget(tmp_path / "budget.db", 1)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        provider = GeminiProvider(http_client=http, model="gemini-3.5-flash-lite", api_key="offline-key")
        cfg = Settings(llm_max_retries=3, llm_backoff_base_s=0, llm_backoff_max_s=0)
        client = ResilientLLMClient(provider, cfg)
        with public_budget_scope(ledger):
            if failure == "application":
                with pytest.raises(RuntimeError):
                    await provider.generate_json(system_prompt="", user_prompt="", json_schema={}, timeout_s=1)
            else:
                result, usage, error = await client.call_json(RequestContext(thread_id="A", dealership="D"),
                    stage="semantic_extraction", system_prompt="", user_prompt="", json_schema={})
                assert result is None
            with pytest.raises(LLMProviderError):
                await provider.generate_json(system_prompt="", user_prompt="verification", json_schema={}, timeout_s=1)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_compatibility_fallback_cannot_bypass_budget(tmp_path):
    calls = []
    def handler(request):
        calls.append(request); return httpx.Response(400, json={"error":"unsupported thinkingConfig"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        provider = GeminiProvider(http_client=http, model="gemini-2.5-flash", api_key="offline-key", thinking_budget=0)
        with public_budget_scope(PublicInferenceBudget(tmp_path / "budget.db", 1)):
            with pytest.raises(LLMProviderError):
                await provider.generate_json(system_prompt="", user_prompt="", json_schema={}, timeout_s=1)
    assert len(calls) == 1


def test_public_mode_fails_closed():
    with pytest.raises(ValueError):
        Settings(deployment_mode="public_demo", process_auth_token="", advisor_auth_token="").validate_deployment()
    Settings(deployment_mode="evaluation").validate_deployment()


@pytest.mark.asyncio
async def test_independent_multiturn_evidence_resolves_only_temporal_ambiguity(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    async with app.router.lifespan_context(app):
        class Incomplete:
            async def extract(self, *args):
                return SemanticProposal(intent="service_booking", slot_date_iso="2027-01-16", slot_is_ambiguous=True)
        app.state.pipeline._extractor = Incomplete()
        art = await app.state.pipeline.process_thread(thread([("customer","Book 2027-01-16"), ("customer","afternoon please")]))
        assert art.ticket.booking.status == "booked"
        assert any(e.event_type == "temporal_ambiguity_resolved" for e in art.events)


def test_public_http_concurrent_budget_and_restart_safe_mode(tmp_path):
    mock_appmod.cfg.failure_rate = 0; mock_appmod.cfg.min_delay_ms = 0; mock_appmod.cfg.max_delay_ms = 0
    mock_appmod.load_state()
    attempts = []
    tools_transport = httpx.ASGITransport(app=mock_appmod.app)
    async def dispatch(request):
        if request.url.host == "provider.local":
            attempts.append(request)
            await asyncio.sleep(.04)
            proposal = {"intent":"other", "issue_category":"none", "mood":"neutral"}
            return httpx.Response(200, json={"candidates":[{"content":{"parts":[{"text":json.dumps(proposal)}]}}],
                                            "usageMetadata":{"promptTokenCount":12,"candidatesTokenCount":8}})
        return await tools_transport.handle_async_request(request)
    cfg = Settings(llm_provider="gemini", llm_model="gemini-3.5-flash-lite", llm_api_key="offline-provider-key",
        llm_base_url="http://provider.local", mock_tools_url="http://mock-tools.local",
        deployment_mode="public_demo", process_auth_token="audit-process-token-long", advisor_auth_token="audit-advisor-token-long",
        cockpit_db_path=str(tmp_path / "cockpit.db"), public_budget_db_path=str(tmp_path / "budget.db"),
        cockpit_seed_samples=False, cockpit_sim_min_interval_s=0,
        cockpit_sim_global_daily_llm_cap=1, cockpit_sim_reviewer_reserve_calls=0)
    payload = {"messages":[{"text":"hello", "phone":mock_appmod.CUSTOMERS[0]["phones"][0]}]}
    http = httpx.AsyncClient(transport=httpx.MockTransport(dispatch))
    with TestClient(create_app(settings=cfg, http_client=http)) as client:
        def send(n): return client.post("/api/cockpit/simulate", json={**payload,"thread_id":f"BUDGET_{n}"})
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(send, range(2)))
        assert all(r.status_code == 200 for r in responses)
        assert sorted(r.json()["snapshot"]["safe_mode"]["active"] for r in responses) == [False, True]
        assert len(attempts) == 1
        assert client.post("/process", json=thread([("customer","hello")])).status_code == 403
    # Rebuild the application with a new provider client, same persistent ledger.
    http2 = httpx.AsyncClient(transport=httpx.MockTransport(dispatch))
    with TestClient(create_app(settings=cfg, http_client=http2)) as client:
        r = client.post("/process", headers={"X-Revora-Eval-Token":cfg.process_auth_token}, json=thread([("customer","hello")], "AFTER_RESTART"))
        assert r.status_code == 200 and r.json()["needs_human"]
        assert len(attempts) == 1


def test_advisor_cookie_isolation_and_ingestion(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as advisor:
        app.state.settings.advisor_auth_token = "advisor-long-test-secret"
        out = advisor.post("/process", json=thread([("customer", "Book 2027-01-16 afternoon")])).json()
        assert advisor.post("/api/cockpit/advisor/login", json={"token":"wrong"}).status_code == 403
        response = advisor.post("/api/cockpit/advisor/login", json={"token":"advisor-long-test-secret"})
        assert response.status_code == 200
        assert "HttpOnly" in response.headers["set-cookie"]
        assert "advisor-long-test-secret" not in response.headers["set-cookie"]
        inbox = advisor.get("/api/cockpit/inbox").json()
        assert [i["thread_id"] for i in inbox["items"]] == ["AUDIT"]
        record = advisor.get("/api/cockpit/threads/AUDIT").json()
        assert record["snapshot"]["flight_recorder_events"]
        assert advisor.post("/api/cockpit/threads/AUDIT/notes", json={"text":"private"}).status_code == 200
        assert advisor.post("/api/cockpit/reset-demo").status_code == 403
        with TestClient(app) as visitor:
            visitor.cookies.set("revora_demo_session", "__live_process__")
            assert visitor.get("/api/cockpit/threads/AUDIT").status_code == 404
        advisor.post("/api/cockpit/advisor/logout")
        assert advisor.get("/api/cockpit/threads/AUDIT").status_code == 404


@pytest.mark.parametrize("intent,date,window", [
    ("service_booking","2027-01-16","afternoon"),
    ("reschedule","2027-01-18","morning"),
    ("reschedule","2027-01-16","morning"),
    ("cancel",None,None), ("payment_query",None,None),
])
def test_replay_matrix_and_capacity(tmp_path, intent, date, window):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as client:
        app.state.pipeline._extractor = ProposalExtractor()
        first = client.post("/process", json=thread([("customer","Book 2027-01-16 afternoon")])).json()
        remaining = mock_appmod.SLOTS[first["booking"]["slot_id"]]["remaining"] if "remaining" in mock_appmod.SLOTS[first["booking"]["slot_id"]] else None
        class Changed:
            async def extract(self, *args):
                return SemanticProposal(intent=intent, slot_date_iso=date, slot_window=window)
        app.state.pipeline._extractor = Changed()
        text = f"Book {date} {window}" if date else "cancel the booking" if intent == "cancel" else "How much is the bill?"
        second = client.post("/process", json=thread([("customer", text)])).json()
        assert len(mock_appmod.TICKETS) == 1
        assert second["booking"]["slot_id"] == first["booking"]["slot_id"]
        if date == "2027-01-16" and window == "afternoon":
            assert second["booking"]["status"] == "booked"
        else:
            assert second["needs_human"]
            assert second["booking"]["status"] == "awaiting_customer"


@pytest.mark.asyncio
async def test_ingress_deadline_includes_lock_wait_and_cancellation(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    async with app.router.lifespan_context(app):
        pipeline = app.state.pipeline
        app.state.settings.request_deadline_s = .12
        class Slow:
            async def extract(self, *args):
                await asyncio.sleep(.3)
                return SemanticProposal(intent="other")
        pipeline._extractor = Slow()
        body = thread([("customer","hello")])
        start = time.monotonic()
        results = await asyncio.gather(pipeline.process_thread(body), pipeline.process_thread(body))
        assert time.monotonic() - start < .25
        assert all(r.ticket.needs_human and not r.ticket.booking.ticket_id for r in results)
        assert len(mock_appmod.TICKETS) == 0
        # Subsequent work acquires the lock; cancelled work did not leak it.
        pipeline._extractor = ProposalExtractor()
        out = await pipeline.process_thread(thread([("customer","Book 2027-01-16 afternoon")]))
        assert out.ticket.booking.ticket_id


def test_connection_exception_cleanup(tmp_path):
    from agent.cockpit_store import CockpitStore
    store = CockpitStore(tmp_path / "exception.db")
    with pytest.raises(RuntimeError):
        with store._connection() as conn:
            raise RuntimeError("transaction interrupted")
    with pytest.raises(sqlite3.ProgrammingError): conn.execute("SELECT 1")
    (tmp_path / "exception.db").unlink()


def test_process_deadline_also_bounds_optional_persistence(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as client:
        app.state.settings.request_deadline_s = .12
        async def slow_store(*args, **kwargs): await asyncio.sleep(.5)
        app.state.store.upsert_snapshot = slow_store
        start = time.monotonic()
        response = client.post("/process", json=thread([("customer","hello")]))
        assert time.monotonic() - start < .3
        assert response.status_code == 200


@pytest.mark.asyncio
async def test_unknown_authoritative_slot_never_claims_requested_appointment(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    async with app.router.lifespan_context(app):
        app.state.pipeline._extractor = ProposalExtractor()
        async def unknown(*args, **kwargs):
            return CreateTicketResult(outcome=ActionOutcome.CONFIRMED,
                ack=TicketCreationAck(ticket_id="EXISTING", slot_id="OPAQUE_UNKNOWN", status="booked", idempotent_replay=True))
        app.state.pipeline._tools.create_ticket = unknown
        out = await app.state.pipeline.process_thread(thread([("customer","Book 2027-01-16 afternoon")]))
        assert out.ticket.needs_human
        assert out.ticket.booking.slot_id == "OPAQUE_UNKNOWN"
        assert out.ticket.booking.status == "awaiting_customer"
        assert out.confirmed_reservation is None


@pytest.mark.asyncio
async def test_concurrent_changed_payloads_preserve_one_ticket_and_capacity(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    async with app.router.lifespan_context(app):
        class FromText:
            async def extract(self, ctx, th, *args):
                date, win = ("2027-01-18", "morning") if "18" in th.messages[0].text else ("2027-01-16", "afternoon")
                return SemanticProposal(intent="service_booking", slot_date_iso=date, slot_window=win)
        app.state.pipeline._extractor = FromText()
        before = sum(s["booked"] for s in mock_appmod.SLOTS.values())
        results = await asyncio.gather(*[app.state.pipeline.process_thread(thread([("customer", text)])) for text in
            ["Book 2027-01-16 afternoon", "Book 2027-01-18 morning"]])
        assert len(mock_appmod.TICKETS) == 1
        assert sum(s["booked"] for s in mock_appmod.SLOTS.values()) == before + 1
        assert results[1].ticket.needs_human
        assert results[1].ticket.booking.slot_id == results[0].ticket.booking.slot_id


@pytest.mark.parametrize("day", ["2027-01-17", "2027-02-20", "2028-02-29"])
def test_valid_unavailable_dates_are_business_outcomes(tmp_path, day):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as client:
        assert client.get(f"/api/cockpit/availability?anchor_date={day}").status_code == 200


@pytest.mark.parametrize("now", ["0001-01-01T00:00:00Z", "9999-12-31T00:00:00Z", "2027-02-29T10:00:00Z", "2027-01-16T10:00:00"])
def test_simulator_timestamp_rejected_before_arithmetic(tmp_path, now):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.post("/api/cockpit/simulate", json={"now":now,"messages":[{"text":"hello"}]}).status_code == 422

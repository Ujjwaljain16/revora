"""Comprehensive tool reliability, idempotency, concurrency, deadline, and mock-server tests."""
import asyncio
import sys
from pathlib import Path

import httpx
import pytest

from agent.config import Settings
from agent.context import RequestContext
from agent.flight_recorder import InMemoryTraceSink
from agent.models import ActionOutcome, SemanticProposal
from agent.pipeline.action_guard import ActionGuardPipeline
from agent.pipeline.coordinator import SingleFlightCoordinator
from agent.pipeline.extractor import DeterministicStubExtractor
from agent.schema_validator import OfficialSchemaValidator
from agent.tools.client import MockToolsClient, derive_idempotency_key

# Isolated test harness access to original mock-tools app (NEVER imported by agent/)
MOCK_TOOLS_DIR = Path(__file__).resolve().parents[1] / "mock-tools"
if str(MOCK_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(MOCK_TOOLS_DIR))
import app as mock_appmod  # noqa: E402

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"


@pytest.fixture(autouse=True)
def reset_mock_tools():
    mock_appmod.cfg.failure_rate = 0.0
    mock_appmod.cfg.min_delay_ms = 0
    mock_appmod.cfg.max_delay_ms = 0
    mock_appmod.load_state()
    yield


def _fast_settings(**overrides) -> Settings:
    base = dict(
        mock_tools_url="http://mock-tools.local",
        schema_dir=SCHEMA_DIR,
        request_deadline_s=30.0,
        commit_reserve_s=10.0,
        tool_connect_timeout_s=2.0,
        tool_read_timeout_s=2.0,
        tool_max_retries=5,
        tool_backoff_base_s=0.01,
        tool_backoff_max_s=0.05,
        tool_jitter_ratio=0.0,
    )
    base.update(overrides)
    return Settings(**base)


def _sample_thread(tid: str = "T_REL_1", text: str = "Book service for 2027-01-14 morning please") -> dict:
    cust = mock_appmod.CUSTOMERS[0]
    return {
        "thread_id": tid,
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-12T10:00:00+05:30",
        "messages": [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": cust["phones"][0],
                "ts": "2027-01-12T09:58:00+05:30",
                "type": "text",
                "text": text,
            }
        ],
    }


def _build_pipeline(
    *,
    http_client: httpx.AsyncClient,
    settings: Settings | None = None,
    extractor=None,
    sink=None,
) -> ActionGuardPipeline:
    cfg = settings or _fast_settings()
    tools = MockToolsClient(http_client, cfg)
    return ActionGuardPipeline(
        settings=cfg,
        tools=tools,
        extractor=extractor or DeterministicStubExtractor(),
        validator=OfficialSchemaValidator(SCHEMA_DIR),
        coordinator=SingleFlightCoordinator(),
        trace_sink=sink or InMemoryTraceSink(),
    )


@pytest.mark.asyncio
async def test_successful_ticket_creation_against_real_mock_tools():
    orig_booked = mock_appmod.SLOTS["S0114M"]["booked"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app)) as client:
        pipe = _build_pipeline(http_client=client)
        art = await pipe.process_thread(_sample_thread("T_OK_1"))

    t = art.ticket
    assert t.booking.status == "booked"
    assert t.booking.slot_id == "S0114M"
    assert t.booking.ticket_id == "T00001"
    assert art.commit_outcome == ActionOutcome.CONFIRMED
    assert len(mock_appmod.TICKETS) == 1
    assert mock_appmod.SLOTS["S0114M"]["booked"] == orig_booked + 1
    assert any(e.event_type == "ticket_creation_acknowledged" for e in art.events)


@pytest.mark.asyncio
async def test_forced_503_before_and_after_commit_with_same_key():
    # Use a middleware transport wrapper on top of real mock_appmod.app to force 503 before, then after, then replay 503
    real_transport = httpx.ASGITransport(app=mock_appmod.app)
    commit_calls = 0

    class FaultInjectingTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            nonlocal commit_calls
            if request.url.path == "/create_ticket":
                commit_calls += 1
                hdrs = dict(request.headers)
                if commit_calls == 1:
                    # Force 503 BEFORE commit
                    hdrs["x-test-force-fail"] = "before"
                elif commit_calls == 2:
                    # Force 503 AFTER commit (server saves ticket + books slot!)
                    hdrs["x-test-force-fail"] = "after"
                elif commit_calls == 3:
                    # Force 503 DURING idempotent replay (mock-tools line 151 triggers this too!)
                    hdrs["x-test-force-fail"] = "after"
                request = httpx.Request(
                    request.method,
                    request.url,
                    headers=hdrs,
                    content=request.content,
                )
            return await real_transport.handle_async_request(request)

    orig_booked = mock_appmod.SLOTS["S0114M"]["booked"]
    async with httpx.AsyncClient(transport=FaultInjectingTransport()) as client:
        pipe = _build_pipeline(http_client=client)
        art = await pipe.process_thread(_sample_thread("T_503_CHAIN"))

    assert commit_calls == 4  # 1: before 503, 2: after 503 (committed), 3: replay 503, 4: 200 replay!
    assert art.commit_outcome == ActionOutcome.CONFIRMED
    assert art.ticket.booking.status == "booked"
    assert art.ticket.booking.slot_id == "S0114M"
    assert art.ticket.booking.ticket_id == "T00001"
    assert len(mock_appmod.TICKETS) == 1
    assert mock_appmod.SLOTS["S0114M"]["booked"] == orig_booked + 1


@pytest.mark.asyncio
async def test_timeout_after_uncertain_commit_recovers_with_same_key_and_immutable_payload():
    real_transport = httpx.ASGITransport(app=mock_appmod.app)
    seen_keys: list[str | None] = []
    seen_bodies: list[bytes] = []
    attempt = 0

    class TimeoutAfterCommitTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            nonlocal attempt
            if request.url.path == "/create_ticket":
                attempt += 1
                seen_keys.append(request.headers.get("idempotency-key"))
                seen_bodies.append(request.content)
                resp = await real_transport.handle_async_request(request)
                if attempt == 1:
                    # Simulate network ReadTimeout AFTER server already processed commit!
                    raise httpx.ReadTimeout("Simulated socket timeout after commit")
                return resp
            return await real_transport.handle_async_request(request)

    async with httpx.AsyncClient(transport=TimeoutAfterCommitTransport()) as client:
        pipe = _build_pipeline(http_client=client)
        art = await pipe.process_thread(_sample_thread("T_TIMEOUT_1"))

    assert attempt == 2
    assert seen_keys[0] == seen_keys[1] == derive_idempotency_key("Sharma Motors Service, Bengaluru", "T_TIMEOUT_1")
    assert seen_bodies[0] == seen_bodies[1]
    assert art.ticket.booking.ticket_id == "T00001"
    assert len(mock_appmod.TICKETS) == 1


@pytest.mark.asyncio
async def test_definitive_409_slot_full_uses_same_key_for_no_slot_fallback():
    # Make S0114M appear available during slot_availability, then fill it right before create_ticket!
    real_transport = httpx.ASGITransport(app=mock_appmod.app)
    keys_used: list[str | None] = []

    class RaceFillBeforeCommitTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.path == "/create_ticket":
                keys_used.append(request.headers.get("idempotency-key"))
                # Fill S0114M on server right before the first create_ticket hits
                s = mock_appmod.SLOTS["S0114M"]
                if s["booked"] < s["capacity"]:
                    s["booked"] = s["capacity"]
            return await real_transport.handle_async_request(request)

    async with httpx.AsyncClient(transport=RaceFillBeforeCommitTransport()) as client:
        pipe = _build_pipeline(http_client=client)
        art = await pipe.process_thread(_sample_thread("T_409_FALLBACK"))

    assert len(keys_used) == 2
    assert keys_used[0] == keys_used[1]  # SAME idempotency key retained!
    assert art.commit_outcome == ActionOutcome.CONFIRMED
    assert art.ticket.booking.status == "awaiting_customer"
    assert art.ticket.booking.slot_id is None
    assert art.ticket.booking.ticket_id == "T00001"
    assert len(mock_appmod.TICKETS) == 1
    assert any(e.event_type == "slot_full_fallback" for e in art.events)


@pytest.mark.asyncio
async def test_reprocess_after_fallback_and_previously_booked_slot_full_before_replay():
    # Scenario A: Run 1 falls back to slot_id=None (S0116M full). Later S0116M opens up and Run 2 re-runs.
    # Server replay returns slot_id=None -> authoritative replay wins & conflict is logged!
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app)) as client:
        pipe = _build_pipeline(http_client=client)
        # S0116M is initially full in slots.json -> Run 1 creates ticket with slot_id=None
        art1 = await pipe.process_thread(_sample_thread("T_REPLAY_A", "Book 2027-01-16 morning"))
        assert art1.ticket.booking.status == "awaiting_customer"
        assert art1.ticket.booking.slot_id is None

        # Now pretend capacity opened and we reprocess same thread without reset
        mock_appmod.SLOTS["S0116M"]["booked"] = 0
        art2 = await pipe.process_thread(_sample_thread("T_REPLAY_A", "Book 2027-01-16 morning"))
        assert art2.ticket.booking.ticket_id == art1.ticket.booking.ticket_id
        assert art2.ticket.booking.slot_id is None  # Replay is authoritative!
        assert any(e.event_type == "replay_plan_conflict" for e in art2.events)
        assert len(mock_appmod.TICKETS) == 1

    # Scenario B: Run 1 books S0114M. Later S0114M fills to capacity. Run 2 sees full -> plans slot_id=None,
    # calls create_ticket with same key -> server replays booked S0114M -> adopted & conflict logged!
    mock_appmod.load_state()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app)) as client:
        pipe = _build_pipeline(http_client=client)
        art1 = await pipe.process_thread(_sample_thread("T_REPLAY_B", "Book 2027-01-14 morning"))
        assert art1.ticket.booking.status == "booked"
        assert art1.ticket.booking.slot_id == "S0114M"

        # Fill S0114M so slot_availability returns available=False on Run 2
        mock_appmod.SLOTS["S0114M"]["booked"] = mock_appmod.SLOTS["S0114M"]["capacity"]
        art2 = await pipe.process_thread(_sample_thread("T_REPLAY_B", "Book 2027-01-14 morning"))
        assert art2.ticket.booking.ticket_id == art1.ticket.booking.ticket_id
        assert art2.ticket.booking.status == "booked"
        assert art2.ticket.booking.slot_id == "S0114M"
        assert any(e.event_type == "replay_plan_conflict" for e in art2.events)
        assert len(mock_appmod.TICKETS) == 1


@pytest.mark.asyncio
async def test_concurrent_identical_requests_create_single_ticket():
    orig_booked = mock_appmod.SLOTS["S0114M"]["booked"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app)) as client:
        pipe = _build_pipeline(http_client=client)
        payload = _sample_thread("T_CONC_SAME")
        results = await asyncio.gather(*[pipe.process_thread(payload) for _ in range(5)])

    ticket_ids = {r.ticket.booking.ticket_id for r in results}
    assert len(ticket_ids) == 1
    assert len(mock_appmod.TICKETS) == 1
    assert mock_appmod.SLOTS["S0114M"]["booked"] == orig_booked + 1


@pytest.mark.asyncio
async def test_concurrent_competing_threads_for_last_slot_never_overbook():
    # Set S0114M to exactly 1 remaining spot
    s = mock_appmod.SLOTS["S0114M"]
    s["booked"] = s["capacity"] - 1

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app)) as client:
        pipe = _build_pipeline(http_client=client)
        r1, r2 = await asyncio.gather(
            pipe.process_thread(_sample_thread("T_RACE_1")),
            pipe.process_thread(_sample_thread("T_RACE_2")),
        )

    statuses = sorted([r1.ticket.booking.status, r2.ticket.booking.status])
    assert statuses == ["awaiting_customer", "booked"]
    assert s["booked"] == s["capacity"]  # Never exceeds capacity!
    assert len(mock_appmod.TICKETS) == 2


@pytest.mark.asyncio
async def test_permanent_tool_unavailability_never_fabricates_booking_or_ticket_id():
    def always_503(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "service_unavailable", "reason": "down"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(always_503)) as client:
        pipe = _build_pipeline(http_client=client, settings=_fast_settings(tool_max_retries=2))
        art = await pipe.process_thread(_sample_thread("T_DOWN"))

    assert art.commit_outcome == ActionOutcome.COMMIT_OUTCOME_UNKNOWN
    assert art.ticket.booking.ticket_id is None
    assert art.ticket.booking.slot_id is None
    assert art.ticket.booking.status != "booked"
    assert art.ticket.needs_human is True
    assert any(e.event_type == "commit_outcome_unknown" for e in art.events)


@pytest.mark.asyncio
async def test_request_deadline_exhaustion_preserves_commit_reserve_and_aborts_cleanly():
    # Verify non-commit lookups respect commit_reserve_s (so lookups stop before starving commit)
    fake_now = [0.0]

    def fake_clock() -> float:
        return fake_now[0]

    ctx = RequestContext(
        thread_id="T_DL",
        dealership="Sharma Motors",
        deadline_s=30.0,
        commit_reserve_s=10.0,
        clock=fake_clock,
    )
    assert ctx.remaining_non_commit_s() == pytest.approx(20.0)
    fake_now[0] = 22.0
    # Non-commit budget is 0, while 8.0s remains exclusively for commit!
    assert ctx.remaining_non_commit_s() == pytest.approx(0.0)
    assert ctx.remaining_s() == pytest.approx(8.0)

    # Verify MockToolsClient refuses non-commit lookup when non-commit budget exhausted
    def ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ticket_id": "T00099", "slot_id": None, "status": "open"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as client:
        tools = MockToolsClient(client, _fast_settings())
        lookup_res = await tools.customer_lookup(ctx, phone="+919999999999")
        assert lookup_res.outcome == ActionOutcome.TEMPORARILY_UNAVAILABLE
        # Yet commit still succeeds using the reserved 8.0s!
        commit_res = await tools.create_ticket(
            ctx,
            customer_id=None,
            intent="other",
            slot_id=None,
            summary="s",
            escalate=False,
            idempotency_key="revora-v1-test",
        )
        assert commit_res.outcome == ActionOutcome.CONFIRMED


@pytest.mark.asyncio
async def test_mock_server_reset_while_agent_running_does_not_serve_stale_tickets():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app)) as client:
        pipe = _build_pipeline(http_client=client)
        art1 = await pipe.process_thread(_sample_thread("T_RESET_1"))
        assert art1.ticket.booking.ticket_id == "T00001"
        assert len(mock_appmod.TICKETS) == 1

        # Simulate evaluator calling /admin/reset between runs while agent stays alive
        mock_appmod.load_state()
        assert len(mock_appmod.TICKETS) == 0

        # Agent must NOT return stale cached T00001; it must actually commit fresh ticket to mock-tools
        art2 = await pipe.process_thread(_sample_thread("T_RESET_1"))
        assert art2.ticket.booking.ticket_id == "T00001"
        assert len(mock_appmod.TICKETS) == 1


def test_runtime_agent_never_references_admin_endpoints_or_raw_mock_data():
    import ast

    agent_dir = Path(__file__).resolve().parents[1] / "agent"
    forbidden = ("/admin/tickets", "/admin/reset", "customers.json", "slots.json", "mock-tools/data")
    for py_file in agent_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        # Collect docstring nodes so explanatory comments/docstrings are ignored, while all runtime string literals are checked
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if (
                    node.body
                    and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)
                ):
                    docstrings.add(node.body[0].value)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in docstrings:
                for token in forbidden:
                    assert token not in node.value, f"Forbidden runtime literal {token!r} in {py_file}"

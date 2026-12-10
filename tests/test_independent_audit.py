"""Independent, synthetic adversarial cases; no live inference or holdout inputs."""
import asyncio
import json
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.config import Settings
from agent.context import RequestContext
from agent.llm.budget import PublicInferenceBudget, provider_post, public_budget_scope
from agent.llm.types import LLMProviderError
from agent.models import ActionOutcome, SemanticProposal, SlotRevision
from agent.tools.client import MockToolsClient
from test_audit_regressions import ProposalExtractor, thread
from test_cockpit_api_and_store import _build_test_client, mock_appmod


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["lookup", "slots", "commit"])
async def test_malformed_success_is_uncertain_not_an_exception(operation):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"broken": True}))) as http:
        tools = MockToolsClient(http, Settings(tool_max_retries=0))
        ctx = RequestContext(thread_id="synthetic", dealership="audit")
        if operation == "lookup":
            result = await tools.customer_lookup(ctx, phone="+919999999991")
        elif operation == "slots":
            result = await tools.slot_availability(ctx, date_str="2027-01-16", window="afternoon")
        else:
            result = await tools.create_ticket(ctx, customer_id=None, intent="other", slot_id=None,
                summary="synthetic", escalate=False, idempotency_key="audit-key")
        expected = ActionOutcome.COMMIT_OUTCOME_UNKNOWN if operation == "commit" else ActionOutcome.TEMPORARILY_UNAVAILABLE
        assert result.outcome == expected


@pytest.mark.asyncio
async def test_500_after_commit_is_unknown():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500, text="response failed"))) as http:
        result = await MockToolsClient(http, Settings(tool_max_retries=0)).create_ticket(
            RequestContext(thread_id="synthetic", dealership="audit"), customer_id=None, intent="other",
            slot_id=None, summary="synthetic", escalate=False, idempotency_key="audit-key")
        assert result.outcome == ActionOutcome.COMMIT_OUTCOME_UNKNOWN


@pytest.mark.asyncio
async def test_unknown_commit_payload_survives_changed_process_request():
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        if len(bodies) == 1:
            return httpx.Response(503, json={"reason": "failed_after_commit"})
        return httpx.Response(200, json={"ticket_id": "synthetic-ticket", "slot_id": "old-slot", "status": "booked", "idempotent_replay": True})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        tools = MockToolsClient(http, Settings(tool_max_retries=0))
        results = []
        for slot in ["old-slot", "new-slot"]:
            results.append(await tools.create_ticket(RequestContext(thread_id="synthetic", dealership="audit"),
                customer_id=None, intent="service_booking", slot_id=slot, summary=slot,
                escalate=False, idempotency_key="same-logical-operation"))
    assert len(bodies) == 1, "Changed requests must not POST after an unresolved commit"
    assert results[1].outcome == ActionOutcome.COMMIT_OUTCOME_UNKNOWN


def test_wrong_date_tool_response_cannot_authorize_another_slot(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as client:
        app.state.pipeline._extractor = ProposalExtractor()
        async def wrong_slot(*args, **kwargs):
            from agent.models import SlotAvailabilityRecord
            from agent.tools.client import SlotCheckResult
            actual = next(s for s in mock_appmod.SLOTS.values() if s["date"] == "2027-01-18" and s["window"] == "morning" and s["booked"] < s["capacity"])
            return SlotCheckResult(outcome=ActionOutcome.CONFIRMED, slot=SlotAvailabilityRecord(
                slot_id=actual["slot_id"], date=actual["date"], window=actual["window"], available=True,
                remaining=actual["capacity"]-actual["booked"]))
        app.state.tools.slot_availability = wrong_slot
        out = client.post("/process", json=thread([("customer", "Book service 2027-01-16 afternoon")])).json()
        assert out["booking"]["status"] != "booked"
        assert all(t["slot_id"] is None for t in mock_appmod.TICKETS)


@pytest.mark.parametrize("text,quote,interest", [
    ("I do not want to buy a new car", "want to buy a new car", "new_car"),
    ("I only need an oil change", "need an oil change", "exchange"),
    ("Mujhe nayi car nahi chahiye", "nayi car", "new_car"),
    ("मुझे नई कार नहीं चाहिए", "नई कार", "new_car"),
])
def test_real_substring_does_not_prove_active_sales_interest(tmp_path, text, quote, interest):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    class WrongSales:
        async def extract(self, *args):
            return SemanticProposal(intent="other", sales_is_lead=True, sales_interest=interest,
                sales_quote=quote, sales_msg_id="m0")
    with TestClient(app) as client:
        app.state.pipeline._extractor = WrongSales()
        out = client.post("/process", json=thread([("customer", text)])).json()
        assert out["sales_lead"]["is_lead"] is False
        assert len(mock_appmod.TICKETS) == 1


def test_model_cannot_invent_registration_to_select_another_customer(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    other = mock_appmod.CUSTOMERS[1]
    class Invented:
        async def extract(self, *args):
            return SemanticProposal(intent="service_booking", vehicle_reg_mention=other["vehicles"][0]["reg_number"],
                slot_date_iso="2027-01-16", slot_window="afternoon")
    body = thread([("customer", "Book service 2027-01-16 afternoon")])
    body["messages"][0]["phone"] = "+919999999991"
    with TestClient(app) as client:
        app.state.pipeline._extractor = Invented()
        out = client.post("/process", json=body).json()
        assert out["customer_id"] is None
        assert out["vehicle"]["reg_number"] is None
        assert all(t["customer_id"] is None for t in mock_appmod.TICKETS)


def test_fabricated_revision_cannot_become_displayed_evidence(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    class FakeEvidence:
        async def extract(self, *args):
            return SemanticProposal(intent="other", slot_revisions=[SlotRevision(
                msg_id="m0", action="confirmed", raw_expression="imaginary appointment", speaker="dealer")])
    with TestClient(app) as client:
        app.state.pipeline._extractor = FakeEvidence()
        client.post("/process", json=thread([("customer", "Hello")]))
        record = client.get("/api/cockpit/threads/AUDIT", headers={"X-Revora-Advisor-Token": "unused"})
        # Inspect actual persisted snapshot independently of advisor auth configuration.
        with sqlite3.connect(tmp_path / "cockpit_test.db") as conn:
            snap = json.loads(conn.execute("SELECT snapshot_json FROM cockpit_records").fetchone()[0])
        assert all(e.get("exact_quote") != "imaginary appointment" for e in snap["supporting_evidence"])


def test_snapshot_failure_is_visible_without_repeating_tool_side_effect(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as client:
        async def broken(*args, **kwargs):
            raise sqlite3.OperationalError("synthetic storage outage")
        app.state.store.upsert_snapshot = broken
        response = client.post("/process", json=thread([("customer", "Hello")]))
        assert response.status_code == 200
        assert response.headers.get("X-Revora-Trace-Persisted") == "false"
        assert len(mock_appmod.TICKETS) == 1


@pytest.mark.asyncio
async def test_unavailable_budget_ledger_fails_closed_with_typed_error(tmp_path):
    path = tmp_path / "directory-not-a-database"; path.mkdir()
    attempts = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: attempts.append(r) or httpx.Response(200))) as http:
        with public_budget_scope(PublicInferenceBudget(path, 1)):
            with pytest.raises(LLMProviderError):
                await provider_post(http, "http://provider.invalid")
    assert not attempts


@pytest.mark.asyncio
async def test_reset_does_not_allow_inflight_simulation_to_restore_record(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    entered, release = asyncio.Event(), asyncio.Event()
    class Slow:
        async def extract(self, *args):
            entered.set(); await release.wait()
            return SemanticProposal(intent="other")
    async with app.router.lifespan_context(app):
        app.state.pipeline._extractor = Slow()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://audit") as client:
            await client.get("/api/cockpit/meta")
            pending = asyncio.create_task(client.post("/api/cockpit/simulate", json={"messages":[{"text":"Hello"}]}))
            await entered.wait()
            assert (await client.post("/api/cockpit/reset-demo")).status_code == 200
            release.set(); await pending
            inbox = (await client.get("/api/cockpit/inbox")).json()
            assert inbox["items"] == [], "An operation from the previous reset generation restored visitor data"


def test_timestamp_order_controls_later_customer_withdrawal(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    body = thread([("customer", "Book service 2027-01-16 afternoon"), ("customer", "Cancel that booking")])
    body["messages"].reverse()
    with TestClient(app) as client:
        app.state.pipeline._extractor = ProposalExtractor()
        out = client.post("/process", json=body).json()
        assert out["booking"]["status"] != "booked"
        assert all(t["slot_id"] is None for t in mock_appmod.TICKETS)


@pytest.mark.asyncio
async def test_deadline_keeps_safety_and_actual_attempt_accounting(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    class Slow:
        async def extract(self, ctx, *args):
            ctx.record("llm_call_started", stage="semantic_extraction", outcome="started")
            for _ in range(3):
                ctx.record("provider_http_attempt_started", stage="semantic_extraction", outcome="started")
            await asyncio.sleep(1)
    async with app.router.lifespan_context(app):
        app.state.pipeline._settings.request_deadline_s = .03
        app.state.pipeline._extractor = Slow()
        art = await app.state.pipeline.process_thread(thread([("customer", "My brakes failed and it is unsafe to drive")]))
        assert art.ticket.escalation.escalate is True
        assert art.ticket.escalation.reason == "safety_risk"
        assert art.ticket.usage.llm_calls == 3
        assert not mock_appmod.TICKETS


@pytest.mark.asyncio
async def test_pending_commit_journal_survives_client_recreation(tmp_path):
    from agent.cockpit_store import CockpitStore
    journal = CockpitStore(tmp_path / "journal.db")
    await journal.init_and_seed(seed_if_empty=False)
    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(503, json={"reason":"failed_after_commit"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        for slot in ["old-slot", "new-slot"]:
            tools = MockToolsClient(http, Settings(tool_max_retries=0), operation_store=journal)
            await tools.create_ticket(RequestContext(thread_id="synthetic", dealership="audit"),
                customer_id=None, intent="service_booking", slot_id=slot, summary="same",
                escalate=False, idempotency_key="same-operation")
    assert len(bodies) == 1


@pytest.mark.asyncio
async def test_partial_identity_lookup_does_not_authorize_known_customer(tmp_path):
    from agent.deterministic.identity import reconcile_identity
    from agent.models import ThreadInput
    from agent.tools.client import LookupResult
    app, _, _ = _build_test_client(tmp_path, seed=False)
    body = thread([("customer", "Book service 2027-01-16 afternoon"), ("customer", "Use this other phone")])
    body["messages"][1]["phone"] = "+919999999992"
    async with app.router.lifespan_context(app):
        original = app.state.tools.customer_lookup
        async def partial(ctx, **kwargs):
            if kwargs.get("phone") == "+919999999992":
                return LookupResult(outcome=ActionOutcome.TEMPORARILY_UNAVAILABLE)
            return await original(ctx, **kwargs)
        app.state.tools.customer_lookup = partial
        app.state.pipeline._extractor = ProposalExtractor()
        art = await app.state.pipeline.process_thread(body)
        assert art.ticket.needs_human is True
        assert all(t["slot_id"] is None for t in mock_appmod.TICKETS)


def test_public_payload_limit_precedes_validation_and_inference(tmp_path):
    app, extractor, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as client:
        app.state.settings.deployment_mode = "public_demo"
        response = client.post("/api/cockpit/simulate", content=b'{"messages":[' + b' ' * 70000,
                               headers={"Content-Type":"application/json"})
        assert response.status_code == 413
        assert extractor.calls == 0


def test_public_visitor_cookie_is_secure(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as client:
        app.state.settings.deployment_mode = "public_demo"
        response = client.get("/api/cockpit/meta")
        cookie = response.headers["set-cookie"].lower()
        assert "secure" in cookie and "httponly" in cookie


@pytest.mark.parametrize("text,escalate", [
    ("My brakes failed and it is unsafe to drive", True),
    ("ब्रेक नहीं लग रहे हैं, गाड़ी चलाना मुश्किल है", True),
    ("Please change the brake pads during routine service", False),
    ("There is no smoke from engine and it is safe to drive", False),
    ("Last year my brakes failed; they work perfectly now", False),
    ("I will send a legal notice", True),
    ("I will not go to consumer court", False),
    ("I am not going to consumer court", False),
    ("I am a lawyer and I will bring my car for service", False),
    ("You are a bunch of idiots", True),
    ("You are not cheaters", False),
])
def test_current_safety_backstop_when_healthy_model_is_wrong(tmp_path, text, escalate):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    class Wrong:
        async def extract(self, *args): return SemanticProposal(intent="other")
    with TestClient(app) as client:
        app.state.pipeline._extractor = Wrong()
        out = client.post("/process", json=thread([("customer", text)])).json()
        assert out["escalation"]["escalate"] == escalate
        assert len(mock_appmod.TICKETS) == 1


def test_truncated_identity_signals_cannot_silently_authorize(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    body = thread([("customer", "Book service 2027-01-16 afternoon")] + [("customer", "Another phone")] * 3)
    for i in [1, 2]: body["messages"][i]["phone"] = f"+91999999999{i}"
    body["messages"][3]["phone"] = mock_appmod.CUSTOMERS[1]["phones"][0]
    with TestClient(app) as client:
        app.state.pipeline._extractor = ProposalExtractor()
        out = client.post("/process", json=body).json()
        assert out["needs_human"] is True
        assert all(t["slot_id"] is None for t in mock_appmod.TICKETS)


def test_unicode_invalid_advisor_credential_returns_403(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app, raise_server_exceptions=False) as client:
        app.state.settings.advisor_auth_token = "synthetic-advisor-token"
        assert client.post("/api/cockpit/advisor/login", json={"token":"गलत पासवर्ड"}).status_code == 403


@pytest.mark.asyncio
async def test_reset_invalidates_already_admitted_note_mutation(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=True)
    entered, release = asyncio.Event(), asyncio.Event()
    async with app.router.lifespan_context(app):
        original = app.state.store.add_note
        async def delayed(*args, **kwargs):
            entered.set(); await release.wait()
            return await original(*args, **kwargs)
        app.state.store.add_note = delayed
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://audit") as client:
            tid = (await client.get("/api/cockpit/inbox")).json()["items"][0]["thread_id"]
            pending = asyncio.create_task(client.post(f"/api/cockpit/threads/{tid}/notes", json={"text":"old generation note"}))
            await entered.wait(); await client.post("/api/cockpit/reset-demo"); release.set()
            assert (await pending).status_code == 409
            rec = (await client.get(f"/api/cockpit/threads/{tid}")).json()
            assert not rec["workflow"]["internal_notes"]


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [b"not-json", b"[]", b'{"usageMetadata":"bad"}',
    b'{"candidates":[7]}', b'{"usageMetadata":{"promptTokenCount":"NaN"}}'])
async def test_malformed_provider_envelope_is_typed_degradation(payload):
    from agent.llm.providers import GeminiProvider, ResilientLLMClient
    from agent.llm.types import LLMErrorCategory
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=payload))) as http:
        cfg = Settings(llm_max_retries=0)
        provider = GeminiProvider(http_client=http, model="gemini-3.5-flash-lite", api_key="offline-fixture")
        result, usage, error = await ResilientLLMClient(provider, cfg).call_json(
            RequestContext(thread_id="synthetic", dealership="audit"), stage="semantic_extraction",
            system_prompt="synthetic", user_prompt="synthetic", json_schema={})
        assert result is None and error.category == LLMErrorCategory.INVALID_OUTPUT
        assert usage.calls == 1 and not usage.usage_available


def test_ambiguous_message_references_prevent_autonomous_booking(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    body = thread([("customer", "Book service 2027-01-16 afternoon"), ("dealer", "I noted that")])
    body["messages"][1]["id"] = body["messages"][0]["id"]
    with TestClient(app) as client:
        app.state.pipeline._extractor = ProposalExtractor()
        out = client.post("/process", json=body).json()
        assert out["needs_human"] and not any(t["slot_id"] for t in mock_appmod.TICKETS)


def test_missing_trace_must_block_supplementary_usage_publication(tmp_path, monkeypatch):
    from scripts import supplementary_metrics
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as client:
        output = client.post("/process", json=thread([("customer", "Hello")], tid="synthetic-evidence")).json()
    labels = tmp_path / "dev/labelled/labels"; labels.mkdir(parents=True)
    (labels/"synthetic-evidence.json").write_text(json.dumps({"thread_id":"synthetic-evidence", "expected":output}))
    run = tmp_path / "evaluation"; (run/"outputs").mkdir(parents=True)
    (run/"outputs/synthetic-evidence.json").write_text(json.dumps({"http_status":200,"output":output}))
    (run/"tool-state.json").write_text(json.dumps({"tickets":mock_appmod.TICKETS}))
    monkeypatch.setattr(supplementary_metrics, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="Incomplete Flight Recorder"):
        supplementary_metrics.measure(run)


@pytest.mark.parametrize("text,interest", [
    ("Please quote the on-road price for an automatic SUV", "new_car"),
    ("We need a seven-seater for our growing family", "new_car"),
    ("Naya car lene ka plan hai, finance options bhejo", "new_car"),
    ("नई गाड़ी खरीदनी है, विकल्प बताएं", "new_car"),
    ("What is the resale value of my current vehicle? I may replace it", "exchange"),
    ("Purani car ka offer kya hai? Ab badalna chahta hoon", "exchange"),
    ("पुरानी गाड़ी की कीमत नई गाड़ी में एडजस्ट होगी?", "exchange"),
    ("Please price a reverse camera and stereo installation", "accessories"),
    ("रिवर्स कैमरा और म्यूज़िक सिस्टम लगवाने का खर्च बताएं", "accessories"),
    ("Seat cover aur floor mats ka catalogue bhej do", "accessories"),
    ("Please send extended warranty options", "extended_warranty"),
    ("Don't forget to send the new car quote", "new_car"),
])
def test_independent_indirect_sales_interest_remains_supported(tmp_path, text, interest):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    class Sales:
        async def extract(self, *args):
            return SemanticProposal(intent="other", sales_is_lead=True, sales_interest=interest, sales_quote=text, sales_msg_id="m0")
    with TestClient(app) as client:
        app.state.pipeline._extractor = Sales()
        out=client.post("/process",json=thread([("customer",text)])).json()
        assert out["sales_lead"]["is_lead"] is True


@pytest.mark.parametrize("component", ["cockpit", "attempt_ledger"])
def test_sqlite_connection_closes_if_wal_configuration_fails(tmp_path, monkeypatch, component):
    from agent.cockpit_store import CockpitStore
    real_connect = sqlite3.connect
    opened = []
    class FailingPragma:
        def __init__(self, conn): self.conn=conn
        def __setattr__(self, name, value):
            if name=="row_factory": self.conn.row_factory=value
            else: object.__setattr__(self,name,value)
        def execute(self, *args): raise sqlite3.OperationalError("synthetic WAL failure")
        def close(self): self.conn.close()
    def connect(*args,**kwargs):
        conn=real_connect(*args,**kwargs);opened.append(conn);return FailingPragma(conn)
    monkeypatch.setattr(sqlite3,"connect",connect)
    with pytest.raises(sqlite3.OperationalError):
        if component=="cockpit": CockpitStore(tmp_path/"failure.db")._connect()
        else:
            from agent.llm.budget import _connect_ledger
            _connect_ledger(tmp_path/"failure.db")
    with pytest.raises(sqlite3.ProgrammingError): opened[0].execute("SELECT 1")


def test_public_deadline_includes_pre_pipeline_store_wait(tmp_path):
    import time
    app, extractor, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as client:
        app.state.settings.deployment_mode="public_demo"
        app.state.settings.request_deadline_s=.08
        original=app.state.store.session_generation
        async def slow(*args):
            await asyncio.sleep(.4)
            return await original(*args)
        app.state.store.session_generation=slow
        start=time.monotonic()
        response=client.post("/api/cockpit/simulate",json={"messages":[{"text":"Hello"}]})
        assert time.monotonic()-start < .3
        assert response.status_code==504 and extractor.calls==0


@pytest.mark.asyncio
async def test_public_attempt_lifecycle_failure_blocks_unrecorded_outbound(tmp_path, monkeypatch):
    ledger=PublicInferenceBudget(tmp_path/"attempts.db",1)
    def broken(*args): raise sqlite3.OperationalError("synthetic ledger write failure")
    monkeypatch.setattr(ledger,"mark_outbound_started",broken)
    observed=[]
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: observed.append(r) or httpx.Response(200))) as http:
        with public_budget_scope(ledger):
            with pytest.raises(LLMProviderError): await provider_post(http,"http://provider.invalid")
    assert not observed
    with sqlite3.connect(ledger.path) as conn:
        assert conn.execute("SELECT attempts FROM inference_budget").fetchone()[0]==1


@pytest.mark.parametrize("field",["public_budget_db_path","cockpit_db_path"])
def test_public_configuration_rejects_memory_only_storage(field):
    cfg=Settings(deployment_mode="public_demo",process_auth_token="synthetic-process-credential",
        advisor_auth_token="synthetic-advisor-credential",**{field:":memory:"})
    with pytest.raises(ValueError): cfg.validate_deployment()


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_name",["gemini","groq"])
async def test_failed_semantic_response_keeps_returned_token_metadata(provider_name):
    from agent.llm.providers import GeminiProvider, OpenAICompatibleProvider, ResilientLLMClient
    data=({"candidates":[{"content":{"parts":[{"text":"not JSON"}]}}],
           "usageMetadata":{"promptTokenCount":11,"candidatesTokenCount":7,"thoughtsTokenCount":3}}
          if provider_name=="gemini" else {"choices":[{"message":{"content":"not JSON"}}],
           "usage":{"prompt_tokens":11,"completion_tokens":10,"completion_tokens_details":{"reasoning_tokens":3}}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json=data))) as http:
        provider=(GeminiProvider(http_client=http,model="gemini-3.5-flash-lite",api_key="offline-fixture")
                  if provider_name=="gemini" else OpenAICompatibleProvider(provider_name="groq",http_client=http,
                    model="offline",api_key="offline-fixture",base_url="http://provider.invalid"))
        result,usage,error=await ResilientLLMClient(provider,Settings(llm_max_retries=0)).call_json(
            RequestContext(thread_id="synthetic",dealership="audit"),stage="semantic_extraction",
            system_prompt="synthetic",user_prompt="synthetic",json_schema={})
        assert result is None and error is not None
        assert usage.calls==1 and usage.prompt_tokens==11 and usage.completion_tokens==10
        assert usage.reasoning_tokens==3 and usage.usage_available


@pytest.mark.asyncio
async def test_gemini_thought_tokens_are_counted_once_in_total_output_usage():
    from agent.llm.providers import GeminiProvider
    data={"candidates":[{"content":{"parts":[{"text":"{}"}]}}],
          "usageMetadata":{"promptTokenCount":11,"candidatesTokenCount":7,"thoughtsTokenCount":3}}
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json=data))) as http:
        result=await GeminiProvider(http_client=http,model="gemini-3.5-flash-lite",api_key="offline-fixture").generate_json(
            system_prompt="synthetic",user_prompt="synthetic",json_schema={},timeout_s=1)
        assert result.usage.completion_tokens==10 and result.usage.reasoning_tokens==3


def test_receipt_reader_ignores_only_inflight_unterminated_tail(tmp_path):
    from agent.flight_recorder import load_execution_receipts
    path=tmp_path/"receipts.jsonl"
    path.write_bytes(b'{"thread_id":"complete"}\n{"partial":"\xf0\x9f')
    assert load_execution_receipts(path)==[{"thread_id":"complete"}]
    path.write_bytes(b'{"thread_id":"complete"}\nnot valid JSON\n')
    with pytest.raises(json.JSONDecodeError): load_execution_receipts(path)

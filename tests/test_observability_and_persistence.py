"""Section 6-10 verification: observability integrity, durable receipts, attempt lifecycle, and parity."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import sqlite3
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.cockpit import build_cockpit_snapshot
from agent.cockpit_store import CockpitStore, LIVE_PROCESS_SESSION
from agent.config import Settings
from agent.context import RequestContext
from agent.conversation import ordered_thread
from agent.flight_recorder import latest_receipts_by_thread, load_execution_receipts
from agent.llm.budget import PublicInferenceBudget, public_budget_scope
from agent.llm.providers import GeminiProvider, ResilientLLMClient
from agent.main import create_app
from agent.models import SemanticProposal
from agent.schema_validator import OfficialSchemaValidator
from test_cockpit_api_and_store import _build_test_client, mock_appmod


def _make_app(tmp_path: Path):
    mock_appmod.cfg.failure_rate = 0.0
    mock_appmod.cfg.min_delay_ms = 0
    mock_appmod.cfg.max_delay_ms = 0
    mock_appmod.load_state()
    db_file = tmp_path / "cockpit.db"
    cfg = Settings(
        mock_tools_url="http://mock-tools.local",
        schema_dir=Path(__file__).resolve().parents[1] / "schema",
        llm_provider="stub",
        llm_model="stub-offline",
        cockpit_db_path=str(db_file),
        cockpit_seed_samples=False,
        advisor_auth_token="advisor-secret-token-for-tests",
    )
    tools_http = httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app))
    store = CockpitStore(db_file)
    app = create_app(settings=cfg, http_client=tools_http, cockpit_store=store)
    return app, store, db_file


def _make_thread(tid: str, texts: list[tuple[str, str]], *, phone: str | None = None) -> dict:
    cust_phone = phone or mock_appmod.CUSTOMERS[0]["phones"][0]
    msgs = []
    for idx, (sender, txt) in enumerate(texts):
        msg = {
            "id": f"m{idx+1}",
            "channel": "whatsapp" if idx % 2 == 0 else "sms",
            "sender": sender,
            "phone": cust_phone,
            "ts": f"2027-01-15T10:{10 + idx:02d}:00+05:30",
            "type": "text",
            "text": txt,
        }
        msgs.append(msg)
    return {
        "thread_id": tid,
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-15T10:30:00+05:30",
        "messages": msgs,
    }


class ControlledExtractor:
    def __init__(self, proposals_by_tid: dict[str, SemanticProposal]) -> None:
        self._map = proposals_by_tid

    async def extract(self, ctx, thread, identity, injection_scan) -> SemanticProposal:
        return self._map.get(thread.thread_id, SemanticProposal(intent="other"))


def test_transient_sqlite_lock_recovers_and_persists(tmp_path):
    app, store, _ = _make_app(tmp_path)
    orig_connect = store._connect
    calls = {"n": 0}

    def flaky_connect():
        calls["n"] += 1
        conn = orig_connect()
        if calls["n"] == 2:
            conn.close()
            raise sqlite3.OperationalError("database is locked")
        return conn

    body = _make_thread("obs-transient-lock", [("customer", "Hello booking status?")])
    with TestClient(app) as client:
        store._connect = flaky_connect  # type: ignore[method-assign]
        resp = client.post("/process", json=body)
        assert resp.status_code == 200
        assert resp.headers["X-Revora-Trace-Persisted"] == "true"
        assert resp.headers["X-Revora-Receipt-Persisted"] == "true"
        rec = client.get(
            "/api/cockpit/threads/obs-transient-lock",
            headers={"X-Revora-Advisor-Token": "advisor-secret-token-for-tests"},
        )
        assert rec.status_code == 200


@pytest.mark.parametrize(
    "fault_kind,expected_cat",
    [
        ("locked", "database_locked"),
        ("unavailable", "database_unavailable"),
        ("transaction", "transaction_error"),
        ("timeout", "storage_timeout"),
        ("serialization", "serialization_error"),
    ],
)
def test_persistent_storage_faults_preserve_ticket_and_emit_redacted_diagnostics(
    tmp_path, caplog, fault_kind: str, expected_cat: str
):
    secret_phrase = "SUPER_SECRET_RAW_CUSTOMER_TEXT_DO_NOT_LOG"
    app, store, db_file = _make_app(tmp_path)

    async def failing_upsert(*args, **kwargs):
        if fault_kind == "locked":
            raise sqlite3.OperationalError("database is locked")
        if fault_kind == "unavailable":
            raise sqlite3.OperationalError("disk I/O error")
        if fault_kind == "transaction":
            raise sqlite3.DatabaseError("cannot commit - transaction failed")
        if fault_kind == "timeout":
            raise TimeoutError("storage timed out")
        raise ValueError("snapshot json serialization invalid")

    body = _make_thread(
        f"obs-fault-{fault_kind}",
        [("customer", f"Book periodic service 2027-01-16 afternoon {secret_phrase}")],
    )
    caplog.set_level(logging.ERROR)
    with TestClient(app) as client:
        app.state.pipeline._extractor = ControlledExtractor(
            {
                body["thread_id"]: SemanticProposal(
                    intent="service_booking",
                    issue_category="periodic_service",
                    slot_date_iso="2027-01-16",
                    slot_window="afternoon",
                )
            }
        )
        store.upsert_snapshot = failing_upsert  # type: ignore[method-assign]
        resp = client.post("/process", json=body)
        assert resp.status_code == 200
        out = resp.json()
        OfficialSchemaValidator(Path(__file__).resolve().parents[1] / "schema").validate_ticket(out)
        assert out["booking"]["ticket_id"] is not None
        assert resp.headers["X-Revora-Trace-Persisted"] == "false"
        assert resp.headers["X-Revora-Receipt-Persisted"] == "true"
        corr_id = resp.headers["X-Revora-Correlation-Id"]

    matching_logs = [r.message for r in caplog.records if "cockpit_snapshot_persistence_failed" in r.message]
    assert matching_logs
    parsed = json.loads(matching_logs[-1])
    assert parsed["correlation_id"] == corr_id
    assert parsed["thread_id"] == body["thread_id"]
    assert parsed["error_category"] == expected_cat
    assert parsed["outcome"] == "failed"
    assert secret_phrase not in matching_logs[-1]

    receipts = latest_receipts_by_thread(db_file.with_suffix(".receipts.jsonl"))
    assert body["thread_id"] in receipts
    assert receipts[body["thread_id"]]["summary"]["ticket_id"] == out["booking"]["ticket_id"]


def test_execution_receipt_sink_failure_never_blocks_ticket_or_logs_silently(tmp_path, caplog):
    app, _, _ = _make_app(tmp_path)
    body = _make_thread("obs-receipt-fail", [("customer", "Need brakes checked tomorrow morning")])
    caplog.set_level(logging.ERROR)
    with TestClient(app) as client:
        async def broken_save(*args, **kwargs):
            raise OSError("no space left on device")

        app.state.pipeline._trace_sink.save_trace = broken_save  # type: ignore[method-assign]
        resp = client.post("/process", json=body)
        assert resp.status_code == 200
        assert resp.headers["X-Revora-Receipt-Persisted"] == "false"
        assert resp.headers["X-Revora-Trace-Persisted"] == "true"

    err_logs = [r.message for r in caplog.records if "execution_receipt_persistence_failed" in r.message]
    assert err_logs
    diag = json.loads(err_logs[-1])
    assert diag["thread_id"] == body["thread_id"]
    assert diag["error_category"] == "filesystem_error"


def test_receipts_survive_ui_retention_pruning_and_store_reopen(tmp_path):
    app, store, db_file = _make_app(tmp_path)
    receipts_path = db_file.with_suffix(".receipts.jsonl")

    body = _make_thread("obs-survivor", [("customer", "Hello from survivor thread 🚗")])
    with TestClient(app) as client:
        r = client.post("/process", json=body)
        assert r.status_code == 200
        assert r.headers["X-Revora-Trace-Persisted"] == "true"
        assert r.headers["X-Revora-Receipt-Persisted"] == "true"
        sample_rec = client.get(
            "/api/cockpit/threads/obs-survivor",
            headers={"X-Revora-Advisor-Token": "advisor-secret-token-for-tests"},
        ).json()
    payload_json = json.dumps(sample_rec["snapshot"])

    with store._connection(prune_visitors=False) as conn:
        store._ensure_schema(conn)
        for i in range(1050):
            conn.execute(
                """
                INSERT INTO cockpit_records (
                    session_id, thread_id, dealership, source_kind, latest_msg_ts, snapshot_json,
                    handover_status, sales_status, internal_notes_json, created_at, updated_at
                ) VALUES (?, ?, 'D', 'live_simulator', '2027-01-15T10:00:00+05:30', ?, 'none', 'not_applicable', '[]', '2027-01-15T10:00:00+05:30', ?)
                """,
                (f"vis_{i % 20:02d}", f"sim_{i:04d}", payload_json, f"2027-01-15T10:{i % 60:02d}:00+00:00"),
            )
        store._prune_visitors(conn)
        conn.commit()
        vis_cnt = conn.execute("SELECT COUNT(*) FROM cockpit_records WHERE session_id LIKE 'vis_%'").fetchone()[0]
        live_cnt = conn.execute("SELECT COUNT(*) FROM cockpit_records WHERE session_id=?", (LIVE_PROCESS_SESSION,)).fetchone()[0]
    assert vis_cnt == 1000
    assert live_cnt == 1

    reopened = CockpitStore(db_file)
    inbox = asyncio.run(reopened.list_inbox(session_id=LIVE_PROCESS_SESSION))
    assert any(it.thread_id == "obs-survivor" for it in inbox.items)
    receipts = load_execution_receipts(receipts_path)
    assert any(r["thread_id"] == "obs-survivor" for r in receipts)


def test_concurrent_same_thread_and_large_unicode_payload_no_duplicates(tmp_path):
    app, _, _ = _make_app(tmp_path)
    unicode_msgs = [
        ("customer", f"मेरी कार 🚗 में आवाज़ आ रही है #{i} — KA-05-AB-1234 जलदी देखो!")
        if i % 2 == 0
        else ("dealer", f"Ji sir, slot note kar liya hai ✅ step {i}")
        for i in range(10)
    ]
    body = _make_thread("obs-concurrent-same", unicode_msgs)

    with TestClient(app) as client:
        def send_once(_):
            return client.post("/process", json=body)

        with ThreadPoolExecutor(4) as pool:
            resps = list(pool.map(send_once, range(6)))

        for r in resps:
            assert r.status_code == 200
            assert r.headers["X-Revora-Trace-Persisted"] == "true"

        inbox = client.get(
            "/api/cockpit/inbox",
            headers={"X-Revora-Advisor-Token": "advisor-secret-token-for-tests"},
        ).json()
        matching = [it for it in inbox["items"] if it["thread_id"] == "obs-concurrent-same"]
        assert len(matching) == 1
        assert len([t for t in mock_appmod.TICKETS if t["thread_id"] == "obs-concurrent-same"]) == 1


@pytest.mark.asyncio
async def test_provider_attempt_lifecycle_accounting_and_advisor_endpoints(tmp_path):
    budget_db = tmp_path / "attempts.db"
    ledger = PublicInferenceBudget(budget_db, cap=10, reserve=2)
    step = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        step["n"] += 1
        if step["n"] == 1:
            return httpx.Response(503, json={"error": {"message": "temporary unavailable"}})
        if step["n"] == 2:
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": json.dumps({"intent": "other", "issue_category": "none", "mood": "neutral"})}]}}],
                    "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 30, "thoughtsTokenCount": 5},
                },
            )
        if step["n"] == 3:
            raise httpx.ReadTimeout("network stall mid-request")
        return httpx.Response(502, json={"error": {"message": "bad gateway"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        provider = GeminiProvider(http_client=http, model="gemini-3.5-flash-lite", api_key="secret-test-key", thinking_budget=0)
        cfg = Settings(llm_max_retries=2, llm_backoff_base_s=0.0, llm_backoff_max_s=0.0)
        client = ResilientLLMClient(provider, cfg)
        ctx1 = RequestContext(thread_id="T-RECON-1", dealership="D", trace_id="corr-001")
        ctx2 = RequestContext(thread_id="T-RECON-2", dealership="D", trace_id="corr-002")

        with public_budget_scope(ledger):
            res, usage, err = await client.call_json(
                ctx1, stage="semantic_extraction", system_prompt="s", user_prompt="u", json_schema={}
            )
            assert res is not None and err is None and usage.calls == 2
            # 3 retries across timeout + 502s (attempt 1: ReadTimeout, attempt 2: 502, attempt 3: 502)
            res2, usage2, err2 = await client.call_json(
                ctx2, stage="semantic_verification", system_prompt="s", user_prompt="u", json_schema={}
            )
            assert res2 is None and err2 is not None and not usage2.usage_available

    rows = ledger.list_attempts()
    assert len(rows) == 5
    assert rows[0]["purpose"] == "primary" and rows[0]["outcome"] == "failed" and rows[0]["http_status"] == 503
    assert rows[0]["usage_available"] == 0 and rows[0]["prompt_tokens"] is None
    assert rows[1]["purpose"] == "retry" and rows[1]["outcome"] == "succeeded" and rows[1]["prompt_tokens"] == 120
    assert rows[1]["reasoning_tokens"] == 5 and rows[1]["usage_available"] == 1
    assert rows[2]["purpose"] == "verification" and rows[2]["lifecycle_state"] == "completed_unknown"
    assert rows[2]["outcome"] == "unknown" and rows[2]["usage_available"] == 0 and rows[2]["prompt_tokens"] is None

    # Pre-network budget reservation row preserves budget_consumed_not_started state independently
    pre_id = ledger.consume(correlation_id="corr-crash", thread_id="T-CRASH", purpose="primary", provider="gemini", model="m")
    crash_row = [r for r in ledger.list_attempts() if r["attempt_id"] == pre_id][0]
    assert crash_row["lifecycle_state"] == "budget_consumed_not_started"
    assert crash_row["started_at_utc"] is None

    with sqlite3.connect(budget_db) as conn:
        budget_total = conn.execute("SELECT SUM(attempts) FROM inference_budget").fetchone()[0]
    assert budget_total == len(ledger.list_attempts())

    app, _, _ = _make_app(tmp_path / "adv")
    with TestClient(app) as tc:
        assert tc.get("/api/cockpit/receipts").status_code == 403
        assert tc.get("/api/cockpit/attempts").status_code == 403
        assert tc.get("/api/cockpit/receipts", headers={"X-Revora-Advisor-Token": "advisor-secret-token-for-tests"}).status_code == 200
        assert tc.get("/api/cockpit/attempts", headers={"X-Revora-Advisor-Token": "advisor-secret-token-for-tests"}).status_code == 200


def test_section10_behavior_preservation_with_and_without_persistence_faults(tmp_path):
    """RC4.1 observability additions must never alter TicketOutput or tool side effects."""
    app_ok, _, _ = _make_app(tmp_path / "ok")
    threads = [
        _make_thread("p-book", [("customer", "Book servicing for 2027-01-16 afternoon")]),
        _make_thread("p-esc", [("customer", "My brakes failed completely, unsafe to drive!")]),
        _make_thread("p-sales", [("customer", "Thinking of trading my old car for a new SUV soon")]),
    ]
    proposals = {
        "p-book": SemanticProposal(intent="service_booking", issue_category="periodic_service", slot_date_iso="2027-01-16", slot_window="afternoon"),
        "p-esc": SemanticProposal(intent="complaint", issue_category="brakes", escalation_safety_risk=True, escalation_quote="brakes failed"),
        "p-sales": SemanticProposal(intent="other", sales_is_lead=True, sales_interest="exchange", sales_quote="trading my old car for a new SUV", sales_msg_id="m1"),
    }
    tickets_ok = {}
    with TestClient(app_ok) as c1:
        app_ok.state.pipeline._extractor = ControlledExtractor(proposals)
        for th in threads:
            tickets_ok[th["thread_id"]] = c1.post("/process", json=th).json()
        tool_state_ok = list(mock_appmod.TICKETS)

    app_fault, store_fault, _ = _make_app(tmp_path / "fault")
    tickets_fault = {}
    with TestClient(app_fault) as c2:
        app_fault.state.pipeline._extractor = ControlledExtractor(proposals)
        async def fail_db(*a, **kw):
            raise sqlite3.OperationalError("database is locked")
        store_fault.upsert_snapshot = fail_db  # type: ignore[method-assign]
        for th in threads:
            tickets_fault[th["thread_id"]] = c2.post("/process", json=th).json()
        tool_state_fault = list(mock_appmod.TICKETS)

    for tid in tickets_ok:
        assert tickets_ok[tid]["intent"] == tickets_fault[tid]["intent"]
        assert tickets_ok[tid]["booking"]["status"] == tickets_fault[tid]["booking"]["status"]
        assert tickets_ok[tid]["booking"]["slot_id"] == tickets_fault[tid]["booking"]["slot_id"]
        assert tickets_ok[tid]["escalation"] == tickets_fault[tid]["escalation"]
        assert tickets_ok[tid]["sales_lead"] == tickets_fault[tid]["sales_lead"]
    assert [(t["thread_id"], t["slot_id"], t["escalate"]) for t in tool_state_ok] == [
        (t["thread_id"], t["slot_id"], t["escalate"]) for t in tool_state_fault
    ]

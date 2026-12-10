"""Backend integration tests for Cockpit SQLite store, API endpoints, seeding, and simulator."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.cockpit_store import CockpitStore
from agent.config import Settings
from agent.main import create_app
from agent.models import SemanticProposal
from agent.pipeline.extractor import SemanticExtractor

MOCK_TOOLS_DIR = Path(__file__).resolve().parents[1] / "mock-tools"
if str(MOCK_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(MOCK_TOOLS_DIR))
import app as mock_appmod  # noqa: E402

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"


class ControlledSimulatorExtractor(SemanticExtractor):
    def __init__(self) -> None:
        self.calls = 0

    async def extract(self, ctx, thread, identity, injection_scan) -> SemanticProposal:
        self.calls += 1
        return SemanticProposal(
            intent="service_booking",
            vehicle_model_mention=mock_appmod.CUSTOMERS[0]["vehicles"][0]["model"],
            issue_category="periodic_service",
            mood="neutral",
            slot_raw_expression="2027-01-16 afternoon",
            slot_date_iso="2027-01-16",
            slot_window="afternoon",
        )


def _build_test_client(
    tmp_path: Path,
    *,
    seed: bool = True,
    global_rpm: int = 20,
    hourly_limit: int = 30,
):
    mock_appmod.cfg.failure_rate = 0.0
    mock_appmod.cfg.min_delay_ms = 0
    mock_appmod.cfg.max_delay_ms = 0
    mock_appmod.load_state()

    db_file = tmp_path / "cockpit_test.db"
    cfg = Settings(
        mock_tools_url="http://mock-tools.local",
        schema_dir=SCHEMA_DIR,
        llm_provider="stub",
        llm_model="stub-offline",
        cockpit_db_path=str(db_file),
        cockpit_seed_samples=seed,
        cockpit_sim_min_interval_s=0.0,
        cockpit_sim_global_rpm=global_rpm,
        cockpit_sim_session_hourly_limit=hourly_limit,
    )
    ext = ControlledSimulatorExtractor()
    tools_http = httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app))
    store = CockpitStore(db_file)
    app = create_app(settings=cfg, extractor=ext, http_client=tools_http, cockpit_store=store)
    return app, ext, db_file


def test_seeded_cockpit_samples_exclude_local_holdout():
    splits = json.loads((Path(__file__).resolve().parents[1] / "docs/splits_manifest.json").read_text(encoding="utf-8"))
    holdout = set(splits["local_holdout"])
    seeds = json.loads((Path(__file__).resolve().parents[1] / "agent/sample_cockpit_seeds.json").read_text(encoding="utf-8"))
    seed_ids = {s["snapshot"]["thread_id"] for s in seeds}
    assert len(seed_ids) >= 12
    assert not (seed_ids & holdout), "Holdout example leaked into cockpit samples!"


def test_cockpit_endpoints_persistence_spa_and_zero_llm_on_browse(tmp_path: Path):
    app, ext, db_file = _build_test_client(tmp_path)
    with TestClient(app) as client:
        # 1. Opening /, /app, /app/nested, assets, and reading inbox makes ZERO LLM calls
        r_landing = client.get("/")
        r_app = client.get("/app")
        r_nested = client.get("/app/sales")
        r_fav = client.get("/favicon.svg")
        r_shot = client.get("/screenshots/cockpit_escalation.png")
        assert r_landing.status_code == 200
        assert r_app.status_code == 200 and r_nested.status_code == 200
        assert r_fav.status_code == 200 and r_shot.status_code == 200
        assert ext.calls == 0

        meta = client.get("/api/cockpit/meta").json()
        assert "Sharma Motors" in meta["dealership"]
        assert "AIza" not in json.dumps(meta)

        inbox = client.get("/api/cockpit/inbox?queue=all").json()
        assert inbox["counts"]["all"] == 15
        assert inbox["counts"]["immediate_attention"] >= 3
        assert inbox["counts"]["waiting_customer"] >= 2
        assert inbox["counts"]["sales_opportunities"] >= 3
        assert ext.calls == 0

        # Search filter works cleanly
        filtered = client.get("/api/cockpit/inbox?queue=all&q=KA51JX1253").json()
        assert any(i["thread_id"] == "D001" for i in filtered["items"])

        # 2. Handover, sales, and note mutations persist across requests
        h_resp = client.post(
            "/api/cockpit/threads/D029/handover",
            json={"status": "assigned_manager", "assigned_to": "Service Manager", "note": "Immediate steering safety call"},
        )
        assert h_resp.status_code == 200
        assert h_resp.json()["workflow"]["handover_status"] == "assigned_manager"

        s_resp = client.post(
            "/api/cockpit/threads/D032/sales",
            json={"status": "handed_to_sales", "note": "Customer wants reverse camera & music system"},
        )
        assert s_resp.status_code == 200
        assert s_resp.json()["workflow"]["sales_status"] == "handed_to_sales"

        n_resp = client.post("/api/cockpit/threads/D029/notes", json={"text": "Spoke to bay lead"})
        assert n_resp.status_code == 200
        assert len(n_resp.json()["workflow"]["internal_notes"]) == 1

        # 3. Availability lookup returns genuine open slots without reserving
        avail = client.get("/api/cockpit/availability?anchor_date=2027-01-16").json()
        assert avail["available_at_lookup_only"] is True
        assert avail["reserved"] is False
        assert len(avail["slots"]) >= 1

        # Graceful unavailable when mock-tools fails permanently
        mock_appmod.cfg.failure_rate = 1.0
        avail_err = client.get("/api/cockpit/availability?anchor_date=2027-01-16").json()
        assert avail_err["tool_unavailable"] is True
        assert avail_err["slots"] == []
        mock_appmod.cfg.failure_rate = 0.0

        # 4. Simulator executes real pipeline + enforces length limits + idempotent thread_id reuse
        too_long = client.post(
            "/api/cockpit/simulate",
            json={"messages": [{"sender": "customer", "channel": "whatsapp", "type": "text", "phone": "+911", "text": "x" * 700}] * 4},
        )
        assert too_long.status_code == 422

        sim = client.post(
            "/api/cockpit/simulate",
            json={
                "scenario_id": "test_booking",
                "messages": [
                    {
                        "sender": "customer",
                        "channel": "whatsapp",
                        "type": "text",
                        "phone": mock_appmod.CUSTOMERS[0]["phones"][0],
                        "text": f"Book {mock_appmod.CUSTOMERS[0]['vehicles'][0]['model']} service 2027-01-16 afternoon",
                    }
                ],
            },
        )
        assert sim.status_code == 200
        sim_data = sim.json()
        assert sim_data["source_kind"] == "live_simulator"
        assert sim_data["snapshot"]["official_ticket"]["booking"]["status"] == "booked"
        assert len(sim_data["snapshot"]["flight_recorder_events"]) >= 3
        assert "credential_scope" not in json.dumps(sim_data)
        assert ext.calls == 1

        saved_cookies = dict(client.cookies)

    # Re-open fresh app against SAME SQLite file with SAME session cookie -> persisted!
    app2, _, _ = _build_test_client(tmp_path)
    with TestClient(app2, cookies=saved_cookies) as client2:
        d029 = client2.get("/api/cockpit/threads/D029").json()
        assert d029["workflow"]["handover_status"] == "assigned_manager"
        assert d029["workflow"]["internal_notes"][0]["text"] == "Spoke to bay lead"

    # Re-open as another visitor (no cookie) -> clean shared demo state, isolated!
    with TestClient(app2) as visitor_b:
        d029_b = visitor_b.get("/api/cockpit/threads/D029").json()
        assert d029_b["workflow"]["handover_status"] == "none"
        assert d029_b["workflow"]["internal_notes"] == []


def test_m6_demo_session_isolation_and_reset_scope(tmp_path: Path):
    app, ext, _ = _build_test_client(tmp_path)
    with TestClient(app) as visitor_a, TestClient(app) as visitor_b:
        # Establish cookies
        assert visitor_a.get("/api/cockpit/meta").status_code == 200
        assert visitor_b.get("/api/cockpit/meta").status_code == 200

        # Visitor A mutates D029 & creates a simulated thread
        assert visitor_a.post(
            "/api/cockpit/threads/D029/handover",
            json={"status": "assigned_manager", "assigned_to": "Manager A", "note": "Visitor A note"},
        ).status_code == 200

        sim_a = visitor_a.post(
            "/api/cockpit/simulate",
            json={
                "scenario_id": "iso_test",
                "messages": [
                    {
                        "sender": "customer",
                        "channel": "whatsapp",
                        "type": "text",
                        "phone": mock_appmod.CUSTOMERS[0]["phones"][0],
                        "text": f"Book {mock_appmod.CUSTOMERS[0]['vehicles'][0]['model']} service 2027-01-16 afternoon",
                    }
                ],
            },
        )
        assert sim_a.status_code == 200
        sim_tid = sim_a.json()["snapshot"]["thread_id"]

        # Visitor B cannot see Visitor A's handover or simulated thread
        b_d029 = visitor_b.get("/api/cockpit/threads/D029").json()
        assert b_d029["workflow"]["handover_status"] == "none"
        assert b_d029["workflow"]["internal_notes"] == []
        assert visitor_b.get(f"/api/cockpit/threads/{sim_tid}").status_code == 404

        # Visitor B calling reset-demo must NOT affect Visitor A
        assert visitor_b.post("/api/cockpit/reset-demo").status_code == 200
        a_d029_after_b_reset = visitor_a.get("/api/cockpit/threads/D029").json()
        assert a_d029_after_b_reset["workflow"]["handover_status"] == "assigned_manager"
        assert visitor_a.get(f"/api/cockpit/threads/{sim_tid}").status_code == 200

        # Visitor A calling reset-demo clears ONLY Visitor A's mutations & keeps shared seeds intact
        assert visitor_a.post("/api/cockpit/reset-demo").status_code == 200
        a_d029_after_own_reset = visitor_a.get("/api/cockpit/threads/D029").json()
        assert a_d029_after_own_reset["workflow"]["handover_status"] == "none"
        assert visitor_a.get(f"/api/cockpit/threads/{sim_tid}").status_code == 404
        assert visitor_a.get("/api/cockpit/inbox?queue=all").json()["counts"]["all"] == 15


def test_m6_simulator_rate_caps_and_non_blocking_process_contract(tmp_path: Path):
    mock_appmod.cfg.failure_rate = 0.0
    mock_appmod.cfg.min_delay_ms = 0
    mock_appmod.cfg.max_delay_ms = 0
    mock_appmod.load_state()
    db_file = tmp_path / "cockpit_cap_test.db"
    cfg = Settings(
        mock_tools_url="http://mock-tools.local",
        schema_dir=SCHEMA_DIR,
        llm_provider="stub",
        llm_model="stub-offline",
        cockpit_db_path=str(db_file),
        cockpit_seed_samples=True,
        cockpit_sim_min_interval_s=0.0,
        cockpit_sim_global_rpm=2,
        cockpit_sim_session_hourly_limit=10,
    )
    ext = ControlledSimulatorExtractor()
    tools_http = httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app))
    store = CockpitStore(db_file)
    app = create_app(settings=cfg, extractor=ext, http_client=tools_http, cockpit_store=store)
    payload = {
        "scenario_id": "rpm_cap",
        "messages": [
            {
                "sender": "customer",
                "channel": "whatsapp",
                "type": "text",
                "phone": mock_appmod.CUSTOMERS[0]["phones"][0],
                "text": "Book Dzire service 2027-01-16 afternoon",
            }
        ],
    }
    with TestClient(app) as client:
        assert client.post("/api/cockpit/simulate", json=payload).status_code == 200
        assert client.post("/api/cockpit/simulate", json=payload).status_code == 200
        capped = client.post("/api/cockpit/simulate", json=payload)
        assert capped.status_code == 429

        # Official POST /process remains exempt from public simulator limits AND survives SQLite errors
        def _boom(*args, **kwargs):
            raise RuntimeError("Simulated SQLite write error")

        store.upsert_thread = _boom  # type: ignore[method-assign]
        proc_resp = client.post(
            "/process",
            json={
                "thread_id": "T_M6_EXEMPT",
                "dealership": "Sharma Motors Service",
                "now": "2027-01-14T10:30:00+05:30",
                "messages": [
                    {
                        "id": "m1",
                        "channel": "whatsapp",
                        "sender": "customer",
                        "phone": mock_appmod.CUSTOMERS[0]["phones"][0],
                        "ts": "2027-01-14T10:30:00+05:30",
                        "type": "text",
                        "text": "Book Dzire service 2027-01-16 afternoon",
                    }
                ],
            },
        )
        assert proc_resp.status_code == 200
        assert proc_resp.json()["thread_id"] == "T_M6_EXEMPT"


def test_m4_public_demo_mode_protects_process_and_offline_extractors_use_no_provider_budget(tmp_path: Path):
    mock_appmod.cfg.failure_rate = 0.0
    mock_appmod.cfg.min_delay_ms = 0
    mock_appmod.cfg.max_delay_ms = 0
    mock_appmod.load_state()
    db_file = tmp_path / "cockpit_pub_sec.db"
    cfg = Settings(
        mock_tools_url="http://mock-tools.local",
        schema_dir=SCHEMA_DIR,
        llm_provider="stub",
        llm_model="stub-offline",
        cockpit_db_path=str(db_file),
        cockpit_seed_samples=False,
        cockpit_sim_min_interval_s=0.0,
        cockpit_sim_global_rpm=20,
        cockpit_sim_session_hourly_limit=20,
        cockpit_sim_global_daily_llm_cap=3,
        cockpit_sim_reviewer_reserve_calls=1,
        public_demo_mode=True,
        process_auth_token="eval-secret-token-for-test",
        advisor_auth_token="advisor-secret-token-for-test",
        public_budget_db_path=str(tmp_path / "public_budget.db"),
        reviewer_demo_token="rev-secret-token-for-test",
    )
    ext = ControlledSimulatorExtractor()
    tools_http = httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app))
    app = create_app(settings=cfg, extractor=ext, http_client=tools_http, cockpit_store=CockpitStore(db_file))
    process_body = {
        "thread_id": "T_PUB_SEC",
        "dealership": "Sharma Motors Service",
        "now": "2027-01-14T10:30:00+05:30",
        "messages": [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": mock_appmod.CUSTOMERS[0]["phones"][0],
                "ts": "2027-01-14T10:30:00+05:30",
                "type": "text",
                "text": "Book Dzire service 2027-01-16 afternoon",
            }
        ],
    }
    sim_body = {
        "scenario_id": "daily_cap_test",
        "messages": [
            {
                "sender": "customer",
                "channel": "whatsapp",
                "type": "text",
                "phone": mock_appmod.CUSTOMERS[0]["phones"][0],
                "text": "Book Dzire service 2027-01-16 afternoon",
            }
        ],
    }
    with TestClient(app) as client:
        # Anonymous POST /process is rejected in public demo mode; authorized eval token succeeds
        assert client.post("/process", json=process_body).status_code == 403
        auth_ok = client.post("/process", json=process_body, headers={"X-Revora-Eval-Token": "eval-secret-token-for-test"})
        assert auth_ok.status_code == 200

        # This controlled extractor performs ZERO provider HTTP attempts. It must consume no inference budget.
        # Real provider attempts, retries and reviewer reserve are covered in test_release_hardening.py.
        assert client.post("/api/cockpit/simulate", json=sim_body).status_code == 200
        assert client.post("/api/cockpit/simulate", json=sim_body).status_code == 200
        assert client.post("/api/cockpit/simulate", json=sim_body).status_code == 200

        # A reviewer using this offline extractor also consumes no inference budget.
        rev_ok = client.post("/api/cockpit/simulate", json=sim_body, headers={"X-Revora-Reviewer-Token": "rev-secret-token-for-test"})
        assert rev_ok.status_code == 200
        assert client.post("/api/cockpit/simulate", json=sim_body, headers={"X-Revora-Reviewer-Token": "rev-secret-token-for-test"}).status_code == 200

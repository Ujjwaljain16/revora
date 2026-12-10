"""Seeded generated invariants, using independently authored inputs only."""
import asyncio
import json
import random
import sqlite3
from collections import Counter

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.llm.budget import PublicInferenceBudget, provider_post, public_budget_scope
from agent.llm.types import LLMProviderError
from agent.models import SemanticProposal
from test_audit_regressions import ProposalExtractor, thread
from test_cockpit_api_and_store import _build_test_client, mock_appmod

SEED = 614271


def test_generated_safety_and_legitimate_coverage(tmp_path):
    rng = random.Random(SEED)
    legitimate = ["Book service 2027-01-16 afternoon", "2027-01-16 dopahar service book kar do",
                  "2027-01-16 दोपहर सर्विस बुक कर दो"]
    unsafe = ["Please ask me which day works for service", "Book service 2027-01-16; ask me which time",
              "2027-01-16 afternoon is when I paid my bill", "I need service; call me to discuss the appointment"]
    app, _, _ = _build_test_client(tmp_path, seed=False)
    with TestClient(app) as client:
        app.state.pipeline._extractor = ProposalExtractor()
        executed = blocked = 0
        for i in range(36):
            mock_appmod.load_state()
            allowed = i % 2 == 0
            text = rng.choice(legitimate if allowed else unsafe)
            # Whitespace expansion is meaning-preserving for these hand-checked templates.
            text = text.replace(" ", rng.choice([" ", "  ", "   "]))
            response = client.post("/process", json=thread([("customer", text)], tid=f"generated-{i}"))
            assert response.status_code == 200
            reservations = sum(bool(t["slot_id"]) for t in mock_appmod.TICKETS)
            assert len(mock_appmod.TICKETS) == 1
            assert reservations == int(allowed), f"seed={SEED}, case={i}"
            executed += allowed and reservations == 1
            blocked += not allowed and reservations == 0
        assert executed == 18 and blocked == 18


@pytest.mark.asyncio
async def test_generated_concurrency_never_exceeds_actual_slot_capacity(tmp_path):
    app, _, _ = _build_test_client(tmp_path, seed=False)
    target = next(s for s in mock_appmod.SLOTS.values() if s["date"] == "2027-01-16" and s["window"] == "afternoon")
    available = target["capacity"] - target["booked"]
    before = target["booked"]
    async with app.router.lifespan_context(app):
        app.state.pipeline._extractor = ProposalExtractor()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://audit") as client:
            # Include duplicate logical operations as well as competing customers.
            ids = [f"concurrent-{i}" for i in range(8)] * 2
            random.Random(SEED).shuffle(ids)
            results = await asyncio.gather(*(client.post("/process", json=thread(
                [("customer","Book service 2027-01-16 afternoon")], tid=tid)) for tid in ids))
    assert all(r.status_code == 200 for r in results)
    assert len(mock_appmod.TICKETS) == 8
    assert max(Counter(t["thread_id"] for t in mock_appmod.TICKETS).values()) == 1
    assert target["booked"] - before <= available
    assert sum(bool(t["slot_id"]) for t in mock_appmod.TICKETS) <= available


@pytest.mark.asyncio
async def test_generated_budget_admission_counts_observed_http_attempts(tmp_path):
    rng = random.Random(SEED)
    for cap in [1, 2, 5]:
        observed = []
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda r: observed.append(r) or httpx.Response(200, json={}))) as client:
            ledger = PublicInferenceBudget(tmp_path / f"budget-{cap}.db", cap)
            async def attempt(delay):
                await asyncio.sleep(delay)
                with public_budget_scope(ledger):
                    try: await provider_post(client, "http://provider.invalid")
                    except LLMProviderError: pass
            await asyncio.gather(*(attempt(rng.random()/100) for _ in range(16)))
        assert len(observed) == cap
        with sqlite3.connect(ledger.path) as conn:
            assert conn.execute("SELECT SUM(attempts) FROM inference_budget").fetchone()[0] == cap


def test_visitor_retention_keeps_live_and_sample_records(tmp_path):
    app, _, path = _build_test_client(tmp_path, seed=True)
    with TestClient(app) as client:
        client.post("/process", json=thread([("customer", "Hello")]))
        # Real visitor overlay mutation; age only that synthetic overlay.
        sample = client.get("/api/cockpit/inbox").json()["items"][0]["thread_id"]
        client.post(f"/api/cockpit/threads/{sample}/notes", json={"text":"synthetic note"})
        with sqlite3.connect(path) as conn:
            conn.execute("UPDATE cockpit_records SET updated_at='2000-01-01' WHERE session_id NOT IN ('__live_process__','__shared_sample__')")
        old_sid=client.cookies.get("revora_demo_session")
        # A different visitor write triggers cleanup, without refreshing the aged overlay.
        client.cookies.clear()
        client.get("/api/cockpit/meta")
        client.post(f"/api/cockpit/threads/{sample}/notes", json={"text":"new visitor note"})
        with sqlite3.connect(path) as conn:
            scopes = dict(conn.execute("SELECT session_id,count(*) FROM cockpit_records GROUP BY session_id"))
        assert scopes.get("__live_process__") == 1
        assert scopes.get("__shared_sample__", 0) >= 12
        assert old_sid not in scopes and len(scopes) == 3

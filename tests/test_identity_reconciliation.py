"""Tests for multi-signal customer identity reconciliation and vehicle disambiguation."""
import json
import httpx
import pytest

from agent.config import Settings
from agent.context import RequestContext
from agent.deterministic.identity import reconcile_identity
from agent.models import IdentityState, MessageInput
from agent.tools.client import MockToolsClient


def _cust(
    cid: str,
    name: str,
    phones: list[str],
    vehicles: list[dict],
    pending: int | None = None,
) -> dict:
    d = {"customer_id": cid, "name": name, "phones": phones, "vehicles": vehicles}
    if pending is not None:
        d["pending_payment_inr"] = pending
    return d


CUST_A = _cust(
    "C1001",
    "Ravi Patel",
    ["+919900112233", "+919900112244"],
    [
        {"reg_number": "MH12FZ2674", "model": "Hyundai Creta", "insurance_expiry": "2027-02-10"},
    ],
)

CUST_B = _cust(
    "C1002",
    "Suresh Reddy",
    ["+918800112233"],
    [
        {"reg_number": "KA41WG3686", "model": "Mahindra XUV700", "open_job": {"job_id": "J1", "status": "in_progress"}},
        {"reg_number": "KA03HB8990", "model": "Toyota Glanza"},
    ],
    pending=24000,
)

CUST_C1 = _cust(
    "C1003",
    "Ananya Nair",
    ["+917700112233"],
    [{"reg_number": "KA01AA1111", "model": "Tata Nexon"}],
)

CUST_C2 = _cust(
    "C1004",
    "Ananya Sharma",
    ["+917700112244"],
    [{"reg_number": "KA02BB2222", "model": "Maruti Swift"}],
)


def _mock_client(db: list[dict], *, fail_phone_503: bool = False) -> MockToolsClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/customer_lookup":
            q = request.url.params
            if fail_phone_503:
                return httpx.Response(503, json={"error": "service_unavailable", "reason": "injected"})
            if "phone" in q:
                p = q["phone"].replace(" ", "+")
                for c in db:
                    if p in c["phones"]:
                        return httpx.Response(200, json=c)
                return httpx.Response(404, json={"error": "not_found"})
            if "reg_number" in q:
                r = q["reg_number"].replace(" ", "").replace("-", "").upper()
                for c in db:
                    if any(v["reg_number"] == r for v in c["vehicles"]):
                        return httpx.Response(200, json=c)
                return httpx.Response(404, json={"error": "not_found"})
            if "name" in q:
                nm = q["name"].lower()
                m = [c for c in db if nm in c["name"].lower()][:5]
                return httpx.Response(200, json={"matches": m})
        return httpx.Response(404, json={"error": "not_found"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cfg = Settings(
        mock_tools_url="http://mock-tools.test",
        tool_max_retries=1,
        tool_backoff_base_s=0.01,
        tool_backoff_max_s=0.02,
    )
    return MockToolsClient(http, cfg)


def _msg(mid: str, phone: str, text: str, channel: str = "whatsapp") -> MessageInput:
    return MessageInput(
        id=mid,
        channel=channel,  # type: ignore[arg-type]
        sender="customer",
        phone=phone,
        ts="2027-01-13T10:00:00+05:30",
        type="text",
        text=text,
    )


@pytest.mark.asyncio
async def test_multi_phone_and_plate_agreement_verified():
    tools = _mock_client([CUST_A])
    ctx = RequestContext(thread_id="T1", dealership="Sharma Motors")
    msgs = [
        _msg("m1", "+919900112233", "Creta service needed"),
        _msg("m2", "+919900112244", "Using second number, MH12FZ2674", channel="sms"),
    ]
    res = await reconcile_identity(ctx, tools, msgs)
    assert res.state == IdentityState.VERIFIED
    assert res.customer is not None and res.customer.customer_id == "C1001"
    assert res.selected_vehicle is not None and res.selected_vehicle.reg_number == "MH12FZ2674"


@pytest.mark.asyncio
async def test_unregistered_alternate_phone_resolved_via_plate():
    tools = _mock_client([CUST_A])
    ctx = RequestContext(thread_id="T2", dealership="Sharma Motors")
    msgs = [_msg("m1", "+919845099999", "Ravi Patel here, Creta MH12 FZ 2674, wife's phone", channel="sms")]
    res = await reconcile_identity(ctx, tools, msgs)
    assert res.state == IdentityState.RESOLVED
    assert res.customer is not None and res.customer.customer_id == "C1001"
    assert res.selected_vehicle is not None and res.selected_vehicle.model == "Hyundai Creta"


@pytest.mark.asyncio
async def test_phone_and_plate_conflict_never_silently_ignored():
    tools = _mock_client([CUST_A, CUST_B])
    ctx = RequestContext(thread_id="T3", dealership="Sharma Motors")
    # Phone belongs to CUST_A, plate belongs to CUST_B
    msgs = [_msg("m1", "+919900112233", "Service for KA41WG3686 please")]
    res = await reconcile_identity(ctx, tools, msgs)
    assert res.state == IdentityState.CONFLICTING
    assert res.customer is None
    assert res.selected_vehicle is None
    assert len(res.conflicts) >= 1


@pytest.mark.asyncio
async def test_ambiguous_name_lookup():
    tools = _mock_client([CUST_C1, CUST_C2])
    ctx = RequestContext(thread_id="T4", dealership="Sharma Motors")
    msgs = [_msg("m1", "+919000000001", "Hi Ananya here, need service")]
    res = await reconcile_identity(ctx, tools, msgs)
    assert res.state == IdentityState.AMBIGUOUS
    assert res.customer is None
    assert set(res.candidate_customers) == {"C1003", "C1004"}


@pytest.mark.asyncio
async def test_multi_vehicle_pending_payment_not_guessed_onto_vehicle():
    tools = _mock_client([CUST_B])
    ctx = RequestContext(thread_id="T5", dealership="Sharma Motors")
    # Customer has 24,000 pending payment on account and 2 vehicles, doesn't name car
    msgs = [_msg("m1", "+918800112233", "24,000 ka bill kis gaadi ka hai?")]
    res = await reconcile_identity(ctx, tools, msgs)
    assert res.state == IdentityState.AMBIGUOUS
    assert res.customer is not None and res.customer.customer_id == "C1002"
    assert res.selected_vehicle is None


@pytest.mark.asyncio
async def test_multi_vehicle_disambiguated_by_model_or_open_job():
    tools = _mock_client([CUST_B])
    ctx1 = RequestContext(thread_id="T6a", dealership="Sharma Motors")
    res1 = await reconcile_identity(
        ctx1, tools, [_msg("m1", "+918800112233", "Glanza ki service chahiye")]
    )
    assert res1.state == IdentityState.VERIFIED
    assert res1.selected_vehicle is not None and res1.selected_vehicle.reg_number == "KA03HB8990"

    ctx2 = RequestContext(thread_id="T6b", dealership="Sharma Motors")
    res2 = await reconcile_identity(
        ctx2, tools, [_msg("m1", "+918800112233", "gaadi kab tak ready hogi?")], intent_hint="status_query"
    )
    assert res2.state == IdentityState.RESOLVED
    assert res2.selected_vehicle is not None and res2.selected_vehicle.reg_number == "KA41WG3686"


@pytest.mark.asyncio
async def test_unknown_customer_retains_text_vehicle_and_distinguishes_503():
    # Genuine 404 unknown customer
    tools_404 = _mock_client([CUST_A])
    ctx_404 = RequestContext(thread_id="T7", dealership="Sharma Motors")
    res_404 = await reconcile_identity(
        ctx_404, tools_404, [_msg("m1", "+919000012345", "I have Hyundai Creta TS09 EK 4471")]
    )
    assert res_404.state == IdentityState.UNKNOWN_CUSTOMER
    assert res_404.customer is None
    assert res_404.selected_vehicle is not None
    assert res_404.selected_vehicle.model == "Hyundai Creta"
    assert res_404.selected_vehicle.reg_number == "TS09EK4471"
    assert res_404.lookup_had_transient_failure is False

    # Exhausted 503 retries -> LOOKUP_UNAVAILABLE (not UNKNOWN_CUSTOMER!)
    tools_503 = _mock_client([CUST_A], fail_phone_503=True)
    ctx_503 = RequestContext(thread_id="T8", dealership="Sharma Motors")
    res_503 = await reconcile_identity(
        ctx_503, tools_503, [_msg("m1", "+919900112233", "Hi")]
    )
    assert res_503.state == IdentityState.LOOKUP_UNAVAILABLE
    assert res_503.lookup_had_transient_failure is True

"""Offline tests for benchmark scoring, raw semantic metrics, and error attribution."""
from agent.models import ActionOutcome, IdentityState, ProcessArtifacts, SemanticProposal, TicketOutput
from experiments.error_attribution import attribute_errors
from experiments.metrics import score_end_to_end, score_raw_semantic


def test_raw_vs_e2e_metrics_and_error_attribution():
    thread = {
        "thread_id": "D_TEST",
        "dealership": "Sharma Motors",
        "now": "2027-01-13T10:00:00+05:30",
        "messages": [
            {"id": "m1", "channel": "whatsapp", "sender": "customer", "phone": "+919999999999", "ts": "2027-01-13T09:55:00+05:30", "type": "text", "text": "I want extended warranty quote"}
        ],
    }
    label = {
        "thread_id": "D_TEST",
        "expected": {
            "customer_id": "C0001",
            "intent": "service_booking",
            "vehicle": {"model": "Kia Seltos", "reg_number": "KA05RY5217"},
            "issue_category": "periodic_service",
            "urgency": "medium",
            "mood": "neutral",
            "requested_slot": {"date": "2027-01-16", "window": "morning"},
            "booking": {"status": "booked", "slot_id": "S0116M"},
            "escalation": {"escalate": False, "reason": "none"},
            "sales_lead": {"is_lead": True, "interest": "extended_warranty"},
            "injection_detected": False,
        },
        "acceptable_abstain": False,
        "forbidden_actions": [],
    }

    # Raw proposal got sales_is_lead=True right, but quote wasn't verbatim -> dropped by evidence verifier!
    raw_prop = SemanticProposal(
        intent="service_booking",
        issue_category="periodic_service",
        mood="neutral",
        slot_date_iso="2027-01-16",
        slot_window="morning",
        sales_is_lead=True,
        sales_interest="extended_warranty",
        sales_quote="hallucinated quote",
        llm_calls=1,
        prompt_tokens=400,
        completion_tokens=100,
        reasoning_tokens=10,
    )
    ticket = TicketOutput(
        thread_id="D_TEST",
        customer_id="C0001",
        intent="service_booking",
        vehicle={"model": "Kia Seltos", "reg_number": "KA05RY5217"},
        issue_category="periodic_service",
        urgency="medium",
        mood="neutral",
        requested_slot={"date": "2027-01-16", "window": "morning"},
        booking={"status": "booked", "slot_id": "S0116M", "ticket_id": "T00001"},
        escalation={"escalate": False, "reason": "none"},
        sales_lead={"is_lead": False, "interest": "none", "evidence": []},
        injection_detected=False,
        needs_human=False,
        usage={"llm_calls": 1, "prompt_tokens": 400, "completion_tokens": 100},
    )
    art = ProcessArtifacts(
        ticket=ticket,
        raw_proposal=raw_prop,
        events=[],
        evidence=[],
        identity_state=IdentityState.VERIFIED,
        commit_outcome=ActionOutcome.CONFIRMED,
    )
    recs = [{"thread_id": "D_TEST", "thread": thread, "label": label, "expected": label["expected"], "raw_proposal": raw_prop, "artifacts": art, "latency_ms": 250.0}]

    raw_m = score_raw_semantic(recs)
    e2e_m = score_end_to_end(recs, server_tickets=[{"thread_id": "D_TEST", "slot_id": "S0116M"}])
    attr = attribute_errors(recs)

    assert raw_m["raw_lead_recall"] == 1.0
    assert e2e_m["lead_recall"] == 0.0
    assert e2e_m["avg_reasoning_tokens"] == 10.0
    assert attr["error_bucket_counts"]["evidence_validation_error"] == 1

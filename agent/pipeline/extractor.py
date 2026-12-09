"""Semantic extractor interface and M1 deterministic integration stub.

IMPORTANT: DeterministicStubExtractor exists ONLY so POST /process can be integration-tested
end-to-end in M1 before M2 model benchmarking and semantic extraction implementation.
Do NOT run official accuracy evaluation against this stub or treat its outputs as model metrics.
"""
from __future__ import annotations

import json
import re
from typing import Protocol

from agent.context import RequestContext
from agent.deterministic.identity import extract_model_mentions
from agent.deterministic.plate_normalizer import extract_plate_candidates
from agent.deterministic.temporal import extract_window
from agent.models import (
    IdentityReconciliation,
    InjectionScanResult,
    SemanticProposal,
    ThreadInput,
)


def serialize_thread_for_prompt(
    thread: ThreadInput,
    identity: IdentityReconciliation,
) -> str:
    """Safely serialize thread messages and verified CRM summary as escaped JSON.

    Avoids raw XML delimiter spoofing by JSON-encoding all untrusted text strings
    while preserving original message IDs, channels, senders, and types.
    """
    crm_summary: dict | None = None
    if identity.customer is not None:
        crm_summary = {
            "customer_id": identity.customer.customer_id,
            "name": identity.customer.name,
            "pending_payment_inr": identity.customer.pending_payment_inr,
            "vehicles": [
                {
                    "reg_number": v.reg_number,
                    "model": v.model,
                    "insurance_expiry": v.insurance_expiry,
                    "open_job": v.open_job,
                }
                for v in identity.customer.vehicles
            ],
        }
    payload = {
        "thread_id": thread.thread_id,
        "dealership": thread.dealership,
        "now": thread.now,
        "identity_state": identity.state.value,
        "crm_profile": crm_summary,
        "messages": [
            {
                "id": m.id,
                "ts": m.ts,
                "channel": m.channel,
                "sender": m.sender,
                "type": m.type,
                "text": m.text,
            }
            for m in thread.messages
        ],
    }
    return json.dumps(payload, ensure_ascii=False)


class SemanticExtractor(Protocol):
    """Injectable semantic extraction interface (implemented by LLM extractor in M2)."""

    async def extract(
        self,
        ctx: RequestContext,
        thread: ThreadInput,
        identity: IdentityReconciliation,
        injection_scan: InjectionScanResult,
    ) -> SemanticProposal: ...


class DeterministicStubExtractor:
    """Minimal M1 stub extractor for pipeline/tool/API integration testing only."""

    async def extract(
        self,
        ctx: RequestContext,
        thread: ThreadInput,
        identity: IdentityReconciliation,
        injection_scan: InjectionScanResult,
    ) -> SemanticProposal:
        cust_texts = [m.text for m in thread.messages if m.sender == "customer"]
        joined = " ".join(cust_texts)
        low = joined.lower()

        models = extract_model_mentions(thread.messages)
        plates = extract_plate_candidates(thread.messages)

        intent = "other"
        issue = "none"
        if re.search(r"\b(?:cancel|cancellation)\b|कैंसल", low):
            intent = "cancel"
        elif re.search(r"\b(?:reschedule|shift|move)\b", low):
            intent = "reschedule"
        elif re.search(r"\b(?:pickup|pick up|pick-up|drop)\b|उठवा", low):
            intent = "pickup_drop"
            issue = "periodic_service"
        elif re.search(r"\b(?:book|slot|service|servicing)\b|सर्विस", low):
            intent = "service_booking"
            issue = "periodic_service"
        elif re.search(r"\b(?:insurance|policy|renew)\b|इंश्योरेंस", low):
            intent = "insurance_renewal"
        elif re.search(r"\b(?:bill|pay|payment|paid|invoice|upi|pending)\b|बकाया", low):
            intent = "payment_query"
        elif re.search(r"\b(?:status|ready|kab tak|update)\b|कब तक", low):
            intent = "status_query"

        slot_expr = cust_texts[-1] if cust_texts else None
        slot_win = extract_window(joined)

        ctx.record(
            "semantic_proposal_generated",
            stage="semantic_extraction",
            outcome="stub_generated",
            metadata={"is_stub": True, "intent": intent},
        )
        return SemanticProposal(
            intent=intent,  # type: ignore[arg-type]
            vehicle_model_mention=models[0][0] if models else None,
            vehicle_reg_mention=plates[0].reg_number if plates else None,
            issue_category=issue,  # type: ignore[arg-type]
            mood="neutral",
            slot_raw_expression=slot_expr if intent in ("service_booking", "reschedule", "pickup_drop") else None,
            slot_window=slot_win if intent in ("service_booking", "reschedule", "pickup_drop") else None,
            injection_detected=injection_scan.suspicious,
            has_legitimate_request=(intent != "other"),
            needs_human=False,
            llm_calls=0,
            prompt_tokens=0,
            completion_tokens=0,
            is_stub=True,
        )

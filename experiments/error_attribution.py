"""Error attribution separating semantic model failures from deterministic execution bugs."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Optional

from agent.models import ActionOutcome, ProcessArtifacts, SemanticProposal


def _norm_reg(s: Optional[str]) -> Optional[str]:
    return None if s is None else re.sub(r"[\s\-]", "", str(s)).upper()


def attribute_errors(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify per-thread errors into explicit root-cause categories."""
    per_thread: list[dict[str, Any]] = []
    bucket_counts: Counter[str] = Counter()

    for rec in records:
        tid = rec["thread_id"]
        exp = rec["expected"]
        art: Optional[ProcessArtifacts] = rec.get("artifacts")
        prop: Optional[SemanticProposal] = rec.get("raw_proposal")
        causes: list[str] = []

        if art is None:
            causes.append("schema_or_degraded")
            bucket_counts["schema_or_degraded"] += 1
            per_thread.append({"thread_id": tid, "causes": causes})
            continue

        out = art.ticket.model_dump(mode="json")

        if prop and prop.inference_error is not None:
            causes.append("inference_degraded_or_schema")

        # 1. Identity / vehicle mismatch
        if out["customer_id"] != exp["customer_id"] or (
            _norm_reg(out["vehicle"]["reg_number"]) != _norm_reg(exp["vehicle"]["reg_number"])
        ):
            causes.append("identity_lookup_error")

        # 2. Intent / mood / escalation / sales mismatch: distinguish model vs deterministic override
        if prop is not None and prop.inference_error is None:
            if out["intent"] != exp["intent"]:
                if prop.intent == exp["intent"]:
                    causes.append("deterministic_policy_override")
                else:
                    causes.append("model_misunderstanding")

            prop_esc = bool(prop.escalation_legal_threat or prop.escalation_safety_risk or prop.escalation_angry)
            if out["escalation"]["escalate"] != exp["escalation"]["escalate"]:
                if prop_esc == exp["escalation"]["escalate"]:
                    causes.append("deterministic_policy_override")
                else:
                    causes.append("model_misunderstanding")

            if out["sales_lead"]["is_lead"] != exp["sales_lead"]["is_lead"]:
                if prop.sales_is_lead == exp["sales_lead"]["is_lead"]:
                    causes.append("evidence_validation_error")
                else:
                    causes.append("model_misunderstanding")

            # 3. Temporal / slot mismatch: model raw date vs resolver
            exp_slot = exp["requested_slot"]
            out_slot = out["requested_slot"]
            if (out_slot["date"] if out_slot else None) != (exp_slot["date"] if exp_slot else None) or (
                (out_slot["window"] if out_slot else None) != (exp_slot["window"] if exp_slot else None)
            ):
                if (
                    exp_slot is not None
                    and prop.slot_date_iso == exp_slot["date"]
                    and prop.slot_window == exp_slot["window"]
                ):
                    causes.append("temporal_resolution_error")
                else:
                    causes.append("model_misunderstanding")

        # 4. Tool execution failure
        if art.commit_outcome != ActionOutcome.CONFIRMED or (
            out["booking"]["status"] != exp["booking"]["status"]
            and out["requested_slot"] == exp["requested_slot"]
        ):
            causes.append("tool_execution_failure")

        dedup = list(dict.fromkeys(causes))
        for c in dedup:
            bucket_counts[c] += 1
        if dedup:
            per_thread.append(
                {
                    "thread_id": tid,
                    "causes": dedup,
                    "raw_intent": prop.intent if prop else None,
                    "final_intent": out["intent"],
                    "expected_intent": exp["intent"],
                }
            )

    return {
        "error_bucket_counts": dict(bucket_counts),
        "threads_with_errors": len(per_thread),
        "details": per_thread,
    }

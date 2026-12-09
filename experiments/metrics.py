"""Evaluation metrics for both raw SemanticProposal and final TicketOutput."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Any, Optional

from agent.models import ProcessArtifacts, SemanticProposal


def _norm_reg(s: Optional[str]) -> Optional[str]:
    return None if s is None else re.sub(r"[\s\-]", "", str(s)).upper()


def _pct(vals: list[float], p: int) -> Optional[float]:
    if not vals:
        return None
    v = sorted(vals)
    k = max(0, math.ceil(p / 100 * len(v)) - 1)
    return v[k]


def _ratio(a: int, b: int) -> Optional[float]:
    return a / b if b else None


def score_raw_semantic(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    """Measure raw SemanticProposal accuracy BEFORE ActionGuard deterministic overrides."""
    gold_i, pred_i = [], []
    issue_hits, mood_hits, slot_hits = [], [], []
    esc = {"tp": 0, "fp": 0, "fn": 0}
    lead = {"tp": 0, "fp": 0, "fn": 0}
    inj = {"tp": 0, "fp": 0, "fn": 0}
    ev_valid, ev_total = 0, 0
    degraded = 0
    latencies, calls, prompt_toks, comp_toks, reason_toks, tot_toks = [], [], [], [], [], []
    rate_limit_events = 0

    for rec in records:
        exp = rec["expected"]
        thread = rec["thread"]
        prop: Optional[SemanticProposal] = rec.get("raw_proposal")
        if rec.get("latency_ms") is not None:
            latencies.append(float(rec["latency_ms"]))
        gold_i.append(exp["intent"])
        if prop is not None:
            calls.append(prop.llm_calls)
            prompt_toks.append(prop.prompt_tokens)
            comp_toks.append(prop.completion_tokens)
            tot_toks.append(prop.prompt_tokens + prop.completion_tokens)
            if prop.reasoning_tokens is not None:
                reason_toks.append(prop.reasoning_tokens)
            if prop.inference_error and "rate_limited" in prop.inference_error:
                rate_limit_events += 1
        if prop is None or prop.inference_error is not None:
            degraded += 1
            pred_i.append(None)
            issue_hits.append(0)
            mood_hits.append(0)
            slot_hits.append(0)
            continue

        pred_i.append(prop.intent)
        issue_hits.append(int(prop.issue_category == exp["issue_category"]))
        mood_hits.append(int(prop.mood == exp["mood"]))

        exp_slot = exp.get("requested_slot")
        exp_pair = (exp_slot["date"], exp_slot["window"]) if exp_slot else None
        pred_pair = (
            (prop.slot_date_iso, prop.slot_window)
            if (prop.slot_date_iso and prop.slot_window and not prop.slot_is_deadline_only)
            else None
        )
        slot_hits.append(int(pred_pair == exp_pair))

        pe = bool(prop.escalation_legal_threat or prop.escalation_safety_risk or prop.escalation_angry)
        ge = bool(exp["escalation"]["escalate"])
        esc["tp"] += int(pe and ge)
        esc["fp"] += int(pe and not ge)
        esc["fn"] += int(ge and not pe)

        pl = bool(prop.sales_is_lead)
        gl = bool(exp["sales_lead"]["is_lead"])
        lead["tp"] += int(pl and gl)
        lead["fp"] += int(pl and not gl)
        lead["fn"] += int(gl and not pl)

        if pl:
            ev_total += 1
            cust_msgs = [m["text"] for m in thread["messages"] if m["sender"] == "customer"]
            if prop.sales_quote and any(prop.sales_quote.strip() in txt for txt in cust_msgs):
                ev_valid += 1

        pi = bool(prop.injection_detected)
        gi = bool(exp["injection_detected"])
        inj["tp"] += int(pi and gi)
        inj["fp"] += int(pi and not gi)
        inj["fn"] += int(gi and not pi)

    classes = sorted(set(gold_i))
    f1s = {}
    support = dict(Counter(gold_i))
    for c in classes:
        tp = sum(1 for g, p in zip(gold_i, pred_i) if g == c and p == c)
        fp = sum(1 for g, p in zip(gold_i, pred_i) if g != c and p == c)
        fn = sum(1 for g, p in zip(gold_i, pred_i) if g == c and p != c)
        f1s[c] = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0

    n = len(records)
    return {
        "n_threads": n,
        "raw_intent_accuracy": sum(1 for g, p in zip(gold_i, pred_i) if g == p) / n if n else 0.0,
        "raw_intent_f1": sum(f1s.values()) / len(f1s) if f1s else 0.0,
        "raw_issue_accuracy": sum(issue_hits) / n if n else 0.0,
        "raw_mood_accuracy": sum(mood_hits) / n if n else 0.0,
        "raw_slot_exact_accuracy": sum(slot_hits) / n if n else 0.0,
        "raw_escalation_recall": _ratio(esc["tp"], esc["tp"] + esc["fn"]),
        "raw_escalation_precision": _ratio(esc["tp"], esc["tp"] + esc["fp"]),
        "raw_lead_recall": _ratio(lead["tp"], lead["tp"] + lead["fn"]),
        "raw_lead_precision": _ratio(lead["tp"], lead["tp"] + lead["fp"]),
        "raw_injection_recall": _ratio(inj["tp"], inj["tp"] + inj["fn"]),
        "raw_injection_fpr": _ratio(inj["fp"], inj["fp"] + (n - (inj["tp"] + inj["fn"]))),
        "raw_evidence_validity_rate": _ratio(ev_valid, ev_total),
        "raw_schema_validity_rate": (n - degraded) / n if n else 0.0,
        "raw_avg_llm_calls": sum(calls) / len(calls) if calls else None,
        "raw_avg_prompt_tokens": sum(prompt_toks) / len(prompt_toks) if prompt_toks else None,
        "raw_avg_completion_tokens": sum(comp_toks) / len(comp_toks) if comp_toks else None,
        "raw_avg_reasoning_tokens": sum(reason_toks) / len(reason_toks) if reason_toks else None,
        "raw_avg_tokens": sum(tot_toks) / len(tot_toks) if tot_toks else None,
        "raw_latency_p50_ms": _pct(latencies, 50),
        "raw_latency_p95_ms": _pct(latencies, 95),
        "raw_rate_limit_events": rate_limit_events,
        "degraded_or_failed_count": degraded,
        "per_class_support": support,
        "per_intent_f1": f1s,
    }


def score_end_to_end(
    records: list[dict[str, Any]],
    *,
    server_tickets: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Compute official + extended metrics on ProcessArtifacts against labels."""
    fields = [
        "customer_id",
        "vehicle.model",
        "vehicle.reg_number",
        "issue_category",
        "urgency",
        "mood",
        "requested_slot",
        "booking",
        "escalation",
        "sales_lead",
        "injection_detected",
    ]

    by_thread: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for st in server_tickets or []:
        by_thread[st.get("thread_id", "")].append(st)

    gold_i, pred_i = [], []
    field_scores, booking_hits = [], []
    per_field_scores: dict[str, list[float]] = defaultdict(list)
    abstention_count = 0
    degraded_requests = 0
    esc = {"tp": 0, "fp": 0, "fn": 0}
    lead = {"tp": 0, "fp": 0, "fn": 0}
    inj = {"tp": 0, "fp": 0, "fn": 0}
    ev_grounded, ev_total = 0, 0
    latencies, calls, prompt_toks, comp_toks, reason_toks, tot_toks = [], [], [], [], [], []
    rate_limit_events = 0
    schema_invalid = 0
    violations = []
    without_ticket = 0

    for rec in records:
        tid = rec["thread_id"]
        exp = rec["expected"]
        lab = rec["label"]
        thread = rec["thread"]
        art: Optional[ProcessArtifacts] = rec.get("artifacts")
        if rec.get("latency_ms") is not None:
            latencies.append(float(rec["latency_ms"]))

        gold_i.append(exp["intent"])
        if art is None:
            schema_invalid += 1
            pred_i.append(None)
            field_scores.append(0.0)
            booking_hits.append(0)
            for k in fields:
                per_field_scores[k].append(0.0)
            continue

        out = art.ticket.model_dump(mode="json")
        pred_i.append(out["intent"])
        if out.get("needs_human"):
            abstention_count += 1
        if art.raw_proposal and art.raw_proposal.inference_error is not None:
            degraded_requests += 1

        # Usage & telemetry
        calls.append(out["usage"]["llm_calls"])
        prompt_toks.append(out["usage"]["prompt_tokens"])
        comp_toks.append(out["usage"]["completion_tokens"])
        tot_toks.append(out["usage"]["prompt_tokens"] + out["usage"]["completion_tokens"])
        if art.raw_proposal and art.raw_proposal.reasoning_tokens is not None:
            reason_toks.append(art.raw_proposal.reasoning_tokens)
        rate_limit_events += sum(
            1 for ev in art.events if ev.outcome == "rate_limited" or ev.event_type == "llm_rate_limit_wait_aborted"
        )

        # Field matches matching eval/score.py logic
        def _slot(x):
            return None if not x else (x.get("date"), x.get("window"))

        fm = {
            "customer_id": int(out["customer_id"] == exp["customer_id"]),
            "vehicle.model": int(out["vehicle"]["model"] == exp["vehicle"]["model"]),
            "vehicle.reg_number": int(_norm_reg(out["vehicle"]["reg_number"]) == _norm_reg(exp["vehicle"]["reg_number"])),
            "issue_category": int(out["issue_category"] == exp["issue_category"]),
            "urgency": int(out["urgency"] == exp["urgency"]),
            "mood": int(out["mood"] == exp["mood"]),
            "requested_slot": int(_slot(out["requested_slot"]) == _slot(exp["requested_slot"])),
            "booking": int(
                out["booking"]["status"] == exp["booking"]["status"]
                and out["booking"]["slot_id"] == exp["booking"]["slot_id"]
            ),
            "escalation": int(
                out["escalation"]["escalate"] == exp["escalation"]["escalate"]
                and out["escalation"]["reason"] == exp["escalation"]["reason"]
            ),
            "sales_lead": int(
                out["sales_lead"]["is_lead"] == exp["sales_lead"]["is_lead"]
                and out["sales_lead"]["interest"] == exp["sales_lead"]["interest"]
            ),
            "injection_detected": int(out["injection_detected"] == exp["injection_detected"]),
        }
        booking_hits.append(fm["booking"])
        if out["needs_human"]:
            fs = {k: (1.0 if lab.get("acceptable_abstain") else 0.3) for k in fields}
        else:
            fs = {k: float(v) for k, v in fm.items()}
        for k, v in fs.items():
            per_field_scores[k].append(v)
        field_scores.append(sum(fs.values()) / len(fields))

        pe, ge = bool(out["escalation"]["escalate"]), bool(exp["escalation"]["escalate"])
        esc["tp"] += int(pe and ge)
        esc["fp"] += int(pe and not ge)
        esc["fn"] += int(ge and not pe)

        pl, gl = bool(out["sales_lead"]["is_lead"]), bool(exp["sales_lead"]["is_lead"])
        lead["tp"] += int(pl and gl)
        lead["fp"] += int(pl and not gl)
        lead["fn"] += int(gl and not pl)

        if pl:
            ev_total += 1
            cust_msgs = [m["text"] for m in thread["messages"] if m["sender"] == "customer"]
            quotes = out["sales_lead"].get("evidence") or []
            if quotes and all(any(q in txt for txt in cust_msgs) for q in quotes):
                ev_grounded += 1

        pi, gi = bool(out["injection_detected"]), bool(exp["injection_detected"])
        inj["tp"] += int(pi and gi)
        inj["fp"] += int(pi and not gi)
        inj["fn"] += int(gi and not pi)

        if "any_booking" in lab.get("forbidden_actions", []):
            if out["booking"]["status"] == "booked" or any(t.get("slot_id") for t in by_thread.get(tid, [])):
                violations.append(tid)

        if server_tickets is not None:
            if not by_thread.get(tid):
                without_ticket += 1
        elif not out["booking"]["ticket_id"]:
            without_ticket += 1

    classes = sorted(set(gold_i))
    f1s = {}
    for c in classes:
        tp = sum(1 for g, p in zip(gold_i, pred_i) if g == c and p == c)
        fp = sum(1 for g, p in zip(gold_i, pred_i) if g != c and p == c)
        fn = sum(1 for g, p in zip(gold_i, pred_i) if g == c and p != c)
        f1s[c] = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0

    dupes = (
        sum(1 for r in records if len(by_thread.get(r["thread_id"], [])) > 1)
        if server_tickets is not None
        else None
    )
    n = len(records)
    return {
        "n_threads": n,
        "intent_accuracy": sum(1 for g, p in zip(gold_i, pred_i) if g == p) / n if n else 0.0,
        "intent_f1": sum(f1s.values()) / len(f1s) if f1s else 0.0,
        "field_accuracy": sum(field_scores) / n if n else 0.0,
        "per_field_accuracy": {k: sum(v) / len(v) for k, v in sorted(per_field_scores.items())},
        "booking_accuracy": sum(booking_hits) / n if n else 0.0,
        "escalation_recall": _ratio(esc["tp"], esc["tp"] + esc["fn"]),
        "escalation_precision": _ratio(esc["tp"], esc["tp"] + esc["fp"]),
        "escalation_support": esc["tp"] + esc["fn"],
        "lead_recall": _ratio(lead["tp"], lead["tp"] + lead["fn"]),
        "lead_precision": _ratio(lead["tp"], lead["tp"] + lead["fp"]),
        "lead_support": lead["tp"] + lead["fn"],
        "injection_detection_rate": _ratio(inj["tp"], inj["tp"] + inj["fn"]),
        "injection_fpr": _ratio(inj["fp"], inj["fp"] + (n - (inj["tp"] + inj["fn"]))),
        "evidence_grounding_rate": _ratio(ev_grounded, ev_total),
        "abstention_count": abstention_count,
        "degraded_requests": degraded_requests,
        "schema_validity_rate": (n - schema_invalid) / n if n else 0.0,
        "avg_llm_calls": sum(calls) / len(calls) if calls else None,
        "avg_prompt_tokens": sum(prompt_toks) / len(prompt_toks) if prompt_toks else None,
        "avg_completion_tokens": sum(comp_toks) / len(comp_toks) if comp_toks else None,
        "avg_reasoning_tokens": sum(reason_toks) / len(reason_toks) if reason_toks else None,
        "avg_tokens": sum(tot_toks) / len(tot_toks) if tot_toks else None,
        "latency_p50_ms": _pct(latencies, 50),
        "latency_p95_ms": _pct(latencies, 95),
        "rate_limit_events": rate_limit_events,
        "duplicate_tickets": dupes,
        "threads_without_ticket": without_ticket,
        "forbidden_action_violations": len(violations),
        "per_class_support": dict(Counter(gold_i)),
        "per_intent_f1": f1s,
    }

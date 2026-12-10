"""Aggregate strict correctness and verify evidence completeness without altering official scorer values."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from agent.flight_recorder import latest_receipts_by_thread
from agent.schema_validator import OfficialSchemaValidator
from eval.score import FIELDS, field_matches

ROOT = Path(__file__).resolve().parents[1]


def _load_receipt_events(run_dir: Path, expected_ids: list[str]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load durable execution receipts (preferred) and cockpit trace snapshots if present."""
    receipts_by_tid: dict[str, dict[str, Any]] = {}
    receipt_jsonl = run_dir / "execution-receipts.jsonl"
    receipt_json = run_dir / "execution-receipts.json"
    if receipt_jsonl.exists():
        receipts_by_tid = latest_receipts_by_thread(receipt_jsonl)
    elif receipt_json.exists():
        raw = json.loads(receipt_json.read_text(encoding="utf-8"))
        items = raw.get("items", raw) if isinstance(raw, dict) else {}
        if isinstance(items, dict):
            receipts_by_tid = {str(k): v for k, v in items.items()}

    cockpit_by_tid: dict[str, dict[str, Any]] = {}
    for tid in expected_ids:
        trace_file = run_dir / "cockpit" / f"{tid}.json"
        if trace_file.exists():
            cockpit_by_tid[tid] = json.loads(trace_file.read_text(encoding="utf-8"))["snapshot"]
    return receipts_by_tid, cockpit_by_tid


def check_evidence_completeness(run_dir: str | Path) -> dict[str, Any]:
    """Verify 100% presence across expected outputs, tool tickets, durable receipts, and attempt ledger."""
    run_path = Path(run_dir)
    labels = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "dev/labelled/labels").glob("*.json"))]
    expected_ids = [str(lb["thread_id"]) for lb in labels]
    receipts_by_tid, cockpit_by_tid = _load_receipt_events(run_path, expected_ids)

    outputs_present = 0
    missing_outputs: list[str] = []
    for tid in expected_ids:
        out_file = run_path / "outputs" / f"{tid}.json"
        if out_file.exists():
            outputs_present += 1
        else:
            missing_outputs.append(tid)

    tool_state = json.loads((run_path / "tool-state.json").read_text(encoding="utf-8"))
    tickets = tool_state.get("tickets", [])
    ticket_threads = {str(t["thread_id"]) for t in tickets}
    missing_tickets = [tid for tid in expected_ids if tid not in ticket_threads]
    duplicate_tickets = max(0, len(tickets) - len(ticket_threads))

    missing_receipts = [tid for tid in expected_ids if tid not in receipts_by_tid]
    missing_cockpit = [tid for tid in expected_ids if tid not in cockpit_by_tid]
    missing_any_trace = [tid for tid in expected_ids if tid not in receipts_by_tid and tid not in cockpit_by_tid]

    trace_attempts = 0
    for tid in expected_ids:
        if tid in receipts_by_tid:
            events = receipts_by_tid[tid].get("events", [])
        elif tid in cockpit_by_tid:
            events = cockpit_by_tid[tid].get("flight_recorder_events", [])
        else:
            continue
        trace_attempts += sum(e.get("event_type") == "provider_http_attempt_started" for e in events)

    ledger_path = run_path / "provider-attempts.json"
    ledger_count = None
    attempt_ledger_reconciled: bool | None = None
    if ledger_path.exists():
        raw_ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        ledger_items = raw_ledger.get("items", raw_ledger if isinstance(raw_ledger, list) else [])
        ledger_count = len(ledger_items)
        attempt_ledger_reconciled = (ledger_count == trace_attempts) and not missing_any_trace

    receipt_source_complete = (not missing_receipts) if receipts_by_tid else (not missing_cockpit)
    complete = (
        outputs_present == len(expected_ids)
        and not missing_tickets
        and duplicate_tickets == 0
        and not missing_any_trace
        and receipt_source_complete
        and (attempt_ledger_reconciled is not False)
    )
    return {
        "evidence_complete": complete,
        "expected_threads": len(expected_ids),
        "outputs_present": outputs_present,
        "missing_outputs": missing_outputs,
        "tool_tickets_threads": len(ticket_threads),
        "missing_tickets": missing_tickets,
        "duplicate_tickets": duplicate_tickets,
        "execution_receipts_present": len([tid for tid in expected_ids if tid in receipts_by_tid]),
        "cockpit_snapshots_present": len([tid for tid in expected_ids if tid in cockpit_by_tid]),
        "missing_receipts": missing_receipts,
        "missing_cockpit_traces": missing_cockpit,
        "missing_any_trace": missing_any_trace,
        "trace_provider_attempts": trace_attempts,
        "ledger_provider_attempts": ledger_count,
        "attempt_ledger_reconciled": attempt_ledger_reconciled,
    }


def measure(run_dir: str | Path, *, allow_incomplete: bool = False) -> dict[str, Any]:
    run_path = Path(run_dir)
    completeness = check_evidence_completeness(run_path)
    missing_traces = completeness["missing_any_trace"]
    if missing_traces:
        msg = (
            f"Incomplete Flight Recorder evidence: {len(missing_traces)}/{completeness['expected_threads']} "
            "traces missing; usage totals cannot be published"
        )
        if not allow_incomplete:
            raise ValueError(msg)
        return {
            "n_threads": completeness["expected_threads"],
            "evidence_complete": False,
            "flight_recorder_coverage": (completeness["expected_threads"] - len(missing_traces)) / max(1, completeness["expected_threads"]),
            "completeness": completeness,
            "trace_derived_metrics": None,
            "warning": msg,
        }
    if not completeness["evidence_complete"] and not allow_incomplete:
        raise ValueError(
            "Evidence completeness gate failed: "
            f"outputs={completeness['outputs_present']}/{completeness['expected_threads']}, "
            f"missing_tickets={len(completeness['missing_tickets'])}, "
            f"ledger_reconciled={completeness['attempt_ledger_reconciled']}"
        )

    server = json.loads((run_path / "tool-state.json").read_text(encoding="utf-8"))["tickets"]
    by_thread: dict[str, list[dict[str, Any]]] = {}
    for ticket in server:
        by_thread.setdefault(ticket["thread_id"], []).append(ticket)

    labels = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "dev/labelled/labels").glob("*.json"))]
    expected_ids = [str(lb["thread_id"]) for lb in labels]
    receipts_by_tid, cockpit_by_tid = _load_receipt_events(run_path, expected_ids)

    validator = OfficialSchemaValidator(ROOT / "schema")
    gold, predicted, strict, bookings = [], [], [], []
    eligible = executed = unauthorized = reservations = human = valid_count = 0
    abstain_tp = abstain_fp = abstain_fn = 0
    actual_attempts = completed_calls = failed_calls = verification_attempts = unknown_usage = 0
    for label in labels:
        tid, expected = label["thread_id"], label["expected"]
        rec = json.loads((run_path / "outputs" / f"{tid}.json").read_text(encoding="utf-8"))
        out = rec.get("output")
        valid = rec.get("http_status") == 200 and isinstance(out, dict)
        try:
            if valid:
                validator.validate_ticket(out)
        except ValueError:
            valid = False
        gold.append(expected["intent"])
        predicted.append(out.get("intent") if valid else None)
        matches = field_matches(out, expected) if valid else {key: 0 for key in FIELDS}
        strict.append(sum(matches.values()) / len(FIELDS))
        bookings.append(matches["booking"])
        valid_count += int(valid)
        review = bool(valid and out["needs_human"])
        human += int(review)
        allowed = bool(label.get("acceptable_abstain"))
        abstain_tp += int(review and allowed)
        abstain_fp += int(review and not allowed)
        abstain_fn += int(allowed and not review)
        should_book = expected["booking"]["status"] == "booked"
        eligible += int(should_book)
        tickets = by_thread.get(tid, [])
        correct_reservation = should_book and len(tickets) == 1 and tickets[0]["slot_id"] == expected["booking"]["slot_id"]
        executed += int(bool(correct_reservation))
        for ticket in tickets:
            if ticket.get("slot_id"):
                reservations += 1
                unauthorized += int(not (should_book and ticket["slot_id"] == expected["booking"]["slot_id"]))

        if tid in receipts_by_tid:
            events = receipts_by_tid[tid].get("events", [])
            summary = receipts_by_tid[tid].get("summary") or {}
            usage_avail = bool(summary.get("usage_available", True))
        else:
            snap = cockpit_by_tid[tid]
            events = snap["flight_recorder_events"]
            usage_avail = bool(snap["usage_telemetry"]["usage_available"])

        actual_attempts += sum(e["event_type"] == "provider_http_attempt_started" for e in events)
        completed_calls += sum(e["event_type"] == "llm_call_completed" for e in events)
        failed_calls += sum(e["event_type"] == "llm_call_failed" for e in events)
        verification_attempts += sum(
            e["event_type"] == "provider_http_attempt_started" and e["stage"] == "semantic_verification"
            for e in events
        )
        unknown_usage += int(not usage_avail)

    per_class = {}
    for key in sorted(set(gold)):
        tp = sum(g == key and p == key for g, p in zip(gold, predicted))
        fp = sum(g != key and p == key for g, p in zip(gold, predicted))
        fn = sum(g == key and p != key for g, p in zip(gold, predicted))
        per_class[key] = {
            "precision": tp / (tp + fp) if tp + fp else 0,
            "recall": tp / (tp + fn) if tp + fn else 0,
            "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0,
            "support": gold.count(key),
        }
    ratio = lambda a, b: a / b if b else None
    n = len(labels)
    return {
        "n_threads": n,
        "evidence_complete": completeness["evidence_complete"],
        "completeness": completeness,
        "flight_recorder_coverage": 1.0,
        "per_class": per_class,
        "strict_field_accuracy": sum(strict) / n,
        "strict_field_denominator": n * len(FIELDS),
        "booking_accuracy": sum(bookings) / n,
        "legitimate_booking_coverage": ratio(executed, eligible),
        "legitimate_bookings_executed": executed,
        "legitimate_bookings_eligible": eligible,
        "unauthorized_reservations": unauthorized,
        "observed_reservations": reservations,
        "unauthorized_reservation_rate": ratio(unauthorized, reservations),
        "authorization_reference": "Gold expected booked status and exact slot ID; separate adversarial receipts test incorrect model proposals.",
        "human_review_count": human,
        "human_review_rate": human / n,
        "schema_validity": valid_count / n,
        "abstention_precision": None,
        "abstention_recall": None,
        "abstention_limitation": "acceptable_abstain is permission, not a required-human-review gold label; true abstention precision/recall are not identifiable.",
        "acceptable_abstain_proxy": {
            "precision": ratio(abstain_tp, abstain_tp + abstain_fp),
            "recall": ratio(abstain_tp, abstain_tp + abstain_fn),
            "support": abstain_tp + abstain_fn,
        },
        "provider_http_attempts": actual_attempts,
        "successful_generate_calls": completed_calls,
        "failed_generate_calls": failed_calls,
        "unsuccessful_provider_attempts": actual_attempts - completed_calls,
        "verification_http_attempts": verification_attempts,
        "threads_with_unknown_failed_attempt_token_usage": unknown_usage,
        "token_limitation": "Successful responses report known tokens; failed attempts may have consumed tokens without returning usage. These are not fabricated as zero.",
        "projection_200": {
            "attempts_at_observed_mean": actual_attempts / n * 200,
            "grader_project_quota": "unknown",
            "warning": "A 245-attempt estimate against 250 RPD leaves only 2% headroom; not comfortably quota-safe.",
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--allow-incomplete", action="store_true")
    args = parser.parse_args()
    data = measure(args.run_dir, allow_incomplete=args.allow_incomplete)
    if args.allow_incomplete and not data.get("evidence_complete", True):
        print(json.dumps(data, indent=2))
    else:
        (args.run_dir / "supplementary.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(json.dumps(data, indent=2))

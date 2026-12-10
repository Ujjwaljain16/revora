"""Aggregate strict correctness from an official run; never changes official scorer values."""
from collections import Counter
import json
from pathlib import Path
import sys

from eval.score import field_matches, FIELDS
from agent.schema_validator import OfficialSchemaValidator

ROOT = Path(__file__).resolve().parents[1]


def measure(run_dir):
    run_dir = Path(run_dir)
    server = json.loads((run_dir / "tool-state.json").read_text(encoding="utf-8"))["tickets"]
    by_thread = {}
    for ticket in server: by_thread.setdefault(ticket["thread_id"], []).append(ticket)
    labels = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT/"dev/labelled/labels").glob("*.json"))]
    validator = OfficialSchemaValidator(ROOT / "schema")
    gold, predicted, strict, bookings = [], [], [], []
    eligible = executed = unauthorized = reservations = human = valid_count = 0
    abstain_tp = abstain_fp = abstain_fn = 0
    actual_attempts = completed_calls = failed_calls = verification_attempts = unknown_usage = 0
    for label in labels:
        tid, expected = label["thread_id"], label["expected"]
        rec = json.loads((run_dir/"outputs"/f"{tid}.json").read_text(encoding="utf-8"))
        out = rec.get("output")
        valid = rec.get("http_status") == 200 and isinstance(out, dict)
        try:
            if valid: validator.validate_ticket(out)
        except ValueError: valid = False
        gold.append(expected["intent"]); predicted.append(out.get("intent") if valid else None)
        matches = field_matches(out, expected) if valid else {key:0 for key in FIELDS}
        strict.append(sum(matches.values())/len(FIELDS)); bookings.append(matches["booking"])
        valid_count += valid
        review = bool(valid and out["needs_human"]); human += review
        allowed = bool(label.get("acceptable_abstain"))
        abstain_tp += review and allowed; abstain_fp += review and not allowed; abstain_fn += allowed and not review
        should_book = expected["booking"]["status"] == "booked"
        eligible += should_book
        tickets = by_thread.get(tid, [])
        correct_reservation = should_book and len(tickets) == 1 and tickets[0]["slot_id"] == expected["booking"]["slot_id"]
        executed += bool(correct_reservation)
        for ticket in tickets:
            if ticket.get("slot_id"):
                reservations += 1
                unauthorized += not (should_book and ticket["slot_id"] == expected["booking"]["slot_id"])
        trace_file = run_dir/"cockpit"/f"{tid}.json"
        if trace_file.exists():
            snap = json.loads(trace_file.read_text(encoding="utf-8"))["snapshot"]
            events = snap["flight_recorder_events"]
            actual_attempts += sum(e["event_type"] == "provider_http_attempt_started" for e in events)
            completed_calls += sum(e["event_type"] == "llm_call_completed" for e in events)
            failed_calls += sum(e["event_type"] == "llm_call_failed" for e in events)
            verification_attempts += sum(e["event_type"] == "provider_http_attempt_started" and e["stage"] == "semantic_verification" for e in events)
            unknown_usage += not snap["usage_telemetry"]["usage_available"]
    per_class = {}
    for key in sorted(set(gold)):
        tp = sum(g == key and p == key for g,p in zip(gold,predicted))
        fp = sum(g != key and p == key for g,p in zip(gold,predicted))
        fn = sum(g == key and p != key for g,p in zip(gold,predicted))
        per_class[key] = {"precision":tp/(tp+fp) if tp+fp else 0,"recall":tp/(tp+fn) if tp+fn else 0,
                          "f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0,"support":gold.count(key)}
    ratio = lambda a,b: a/b if b else None
    n = len(labels)
    return {"n_threads":n,"per_class":per_class,"strict_field_accuracy":sum(strict)/n,
        "strict_field_denominator":n*len(FIELDS),"booking_accuracy":sum(bookings)/n,
        "legitimate_booking_coverage":ratio(executed,eligible),"legitimate_bookings_executed":executed,"legitimate_bookings_eligible":eligible,
        "unauthorized_reservations":unauthorized,"observed_reservations":reservations,"unauthorized_reservation_rate":ratio(unauthorized,reservations),
        "authorization_reference":"Gold expected booked status and exact slot ID; separate adversarial receipts test incorrect model proposals.",
        "human_review_count":human,"human_review_rate":human/n,"schema_validity":valid_count/n,
        "abstention_precision":None,"abstention_recall":None,
        "abstention_limitation":"acceptable_abstain is permission, not a required-human-review gold label; true abstention precision/recall are not identifiable.",
        "acceptable_abstain_proxy":{"precision":ratio(abstain_tp,abstain_tp+abstain_fp),"recall":ratio(abstain_tp,abstain_tp+abstain_fn),"support":abstain_tp+abstain_fn},
        "provider_http_attempts":actual_attempts,"successful_generate_calls":completed_calls,"failed_generate_calls":failed_calls,
        "unsuccessful_provider_attempts":actual_attempts-completed_calls,
        "verification_http_attempts":verification_attempts,"threads_with_unknown_failed_attempt_token_usage":unknown_usage,
        "token_limitation":"Successful responses report known tokens; failed attempts may have consumed tokens without returning usage. These are not fabricated as zero.",
        "projection_200":{"attempts_at_observed_mean":actual_attempts/n*200,"grader_project_quota":"unknown",
            "warning":"A 245-attempt estimate against 250 RPD leaves only 2% headroom; not comfortably quota-safe."}}


if __name__ == "__main__":
    folder = Path(sys.argv[1]); data = measure(folder)
    (folder/"supplementary.json").write_text(json.dumps(data,indent=2),encoding="utf-8")
    print(json.dumps(data,indent=2))

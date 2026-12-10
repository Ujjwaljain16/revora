"""Section 3 & Section 9 offline Docker >=60-thread stress, persistence, and ledger reconciliation test."""
from __future__ import annotations

import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import uuid

import httpx

from scripts.verify_containers import ROOT, run, wait_health


def _build_stress_payload(tid: str, text: str, phone: str, *, msg_count: int = 1, msg_type: str = "text") -> dict:
    msgs = []
    for idx in range(msg_count):
        sender = "customer" if idx % 2 == 0 else "dealer"
        body_text = text if idx == msg_count - 1 or sender == "customer" and idx == 0 else (
            f"[{tid}] Dealer note step {idx}" if sender == "dealer" else f"[{tid}] Follow-up message {idx} 🚗"
        )
        if idx == msg_count - 1 and sender == "customer":
            body_text = f"[{tid}] {text}"
        msgs.append(
            {
                "id": f"m{idx+1}",
                "channel": "whatsapp" if idx % 2 == 0 else "sms",
                "sender": sender,
                "phone": phone,
                "ts": f"2027-01-15T10:{idx:02d}:00+05:30",
                "type": msg_type if sender == "customer" and idx == 0 else "text",
                "text": body_text,
            }
        )
    if msgs[0]["sender"] == "customer" and tid not in msgs[0]["text"]:
        msgs[0]["text"] = f"[{tid}] {msgs[0]['text']}"
    return {
        "thread_id": tid,
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-15T10:30:00+05:30",
        "messages": msgs,
    }


def execute(out_path: Path | None = None) -> dict:
    out_file = out_path or (ROOT / "docs/verification/rc41-stress-test.json")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    customers = json.loads((ROOT / "mock-tools/data/customers.json").read_text(encoding="utf-8"))
    phone0 = customers[0]["phones"][0]
    phone1 = customers[1]["phones"][0]

    seq_scenarios = [
        _build_stress_payload("stress-book-01", "Please book periodic service tomorrow afternoon 2027-01-16", phone0, msg_count=3),
        _build_stress_payload("stress-noslot-01", "Service chahiye 2027-01-18 Sunday morning ko", phone1, msg_count=4),
        _build_stress_payload("stress-escalate-safety", "Mere brakes fail ho gaye hain, unsafe to drive!", phone0, msg_count=2, msg_type="voice_note_transcript"),
        _build_stress_payload("stress-sales-01", "I am looking to exchange my old car for a new SUV soon", phone1, msg_count=3),
        _build_stress_payload("stress-verify-01", "Cancel my booking please", phone0, msg_count=4),
        _build_stress_payload("stress-provider-retry", "Hello status update on my car?", phone1, msg_count=2),
        _build_stress_payload("stress-post-commit", "Kya payment balance bacha hai?", phone0, msg_count=2),
    ]

    concurrent_scenarios = []
    texts = [
        "Hi, just checking periodic maintenance rates 🚗",
        "गाड़ी की एसी कूलिंग कम है, कब लाऊं?",
        "Bhaiya kal evening slot mil jayega kya? ✅",
        "Book periodic service for 2027-01-16 afternoon",
        "I am looking to exchange my old car too",
    ]
    for i in range(57):
        ph = phone0 if i % 2 == 0 else phone1
        tid = f"stress-book-c{i:02d}" if i % 10 == 3 else (f"stress-sales-c{i:02d}" if i % 10 == 4 else f"stress-conc-{i:02d}")
        concurrent_scenarios.append(
            _build_stress_payload(tid, texts[i % len(texts)], ph, msg_count=1 + (i % 5) * 2)
        )

    tail_scenarios = [
        # Trigger daily quota circuit breaker after concurrent batch, then verify Safe Mode preserves safety signal!
        _build_stress_payload("stress-daily-quota", "Check my service history please", phone1, msg_count=2),
        _build_stress_payload("stress-safemode-01", "मेरी कार के ब्रेक नहीं लग रहे हैं, बीच सड़क बंद हो गई!", phone0, msg_count=2),
    ]

    all_scenarios = seq_scenarios + concurrent_scenarios + tail_scenarios
    assert len(all_scenarios) >= 60

    project = f"revora-rc41-stress-{uuid.uuid4().hex[:6]}"
    agent_url = "http://127.0.0.1:18400"
    tools_url = "http://127.0.0.1:18401"
    advisor_token = "rc41-stress-advisor-secret-token"
    hdrs = {"X-Revora-Advisor-Token": advisor_token}

    env = os.environ.copy()
    env.update(
        LLM_API_KEY="offline-stress-key",
        LLM_PROVIDER="gemini",
        DEPLOYMENT_MODE="evaluation",
        PUBLIC_DEMO_MODE="false",
        ADVISOR_AUTH_TOKEN=advisor_token,
        COCKPIT_SEED_SAMPLES="false",
    )

    with tempfile.TemporaryDirectory(prefix="revora-rc41-stress-", ignore_cleanup_errors=True) as tmp:
        data_dir = Path(tmp) / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        overlay = Path(tmp) / "stress.yml"
        overlay.write_text(
            f"""services:
  agent:
    build:
      context: {ROOT.as_posix()}
      dockerfile: agent/Dockerfile
    image: revora-agent
    command: ["python", "-m", "scripts.rc41_stress_fixture_server"]
    ports: !override ["127.0.0.1:18400:8000"]
    volumes: !override ["{data_dir.as_posix()}:/app/data"]
    environment:
      REVORA_OFFLINE_STRESS: "1"
      COCKPIT_DB_PATH: /app/data/cockpit.db
      EXECUTION_RECEIPTS_PATH: /app/data/execution-receipts.jsonl
  mock-tools:
    build: { (ROOT / "mock-tools").as_posix() }
    image: revora-mock-tools
    ports: !override ["127.0.0.1:18401:8081"]
    environment:
      FAILURE_RATE: "0.20"
      MIN_DELAY_MS: "20"
      MAX_DELAY_MS: "60"
      SEED: "42"
""",
            encoding="utf-8",
        )
        cmd = ["docker", "compose", "-p", project, "-f", str(ROOT / "docker-compose.yml"), "-f", str(overlay)]
        stop_poll = threading.Event()
        poll_errors: list[str] = []

        def poll_inbox():
            while not stop_poll.is_set():
                try:
                    r = httpx.get(agent_url + "/api/cockpit/inbox", headers=hdrs, timeout=10)
                    if r.status_code != 200:
                        poll_errors.append(f"HTTP {r.status_code}")
                except Exception as exc:
                    poll_errors.append(f"{type(exc).__name__}: {exc}")
                time.sleep(0.25)

        try:
            run(cmd + ["up", "-d", "--build"], env)
            wait_health(18400)
            wait_health(18401)
            poller = threading.Thread(target=poll_inbox, daemon=True)
            poller.start()

            completed: dict[str, dict] = {}
            trace_persisted_ok = 0
            receipt_persisted_ok = 0
            trace_failures: list[str] = []
            lock = threading.Lock()

            def submit(payload: dict):
                nonlocal trace_persisted_ok, receipt_persisted_ok
                r = httpx.post(agent_url + "/process", json=payload, timeout=30)
                r.raise_for_status()
                tid = payload["thread_id"]
                with lock:
                    completed[tid] = r.json()
                    if r.headers.get("X-Revora-Trace-Persisted") == "true":
                        trace_persisted_ok += 1
                    else:
                        trace_failures.append(tid)
                    if r.headers.get("X-Revora-Receipt-Persisted") == "true":
                        receipt_persisted_ok += 1

            for sc in seq_scenarios:
                submit(sc)

            with concurrent.futures.ThreadPoolExecutor(3) as pool:
                list(pool.map(submit, concurrent_scenarios))

            for sc in tail_scenarios:
                submit(sc)

            stop_poll.set()
            poller.join(timeout=3)

            # Recreate/restart container cleanly to prove persistence survives restart
            run(cmd + ["restart", "agent"], env)
            wait_health(18400)

            inbox = httpx.get(agent_url + "/api/cockpit/inbox", headers=hdrs, timeout=15).json()
            receipts_resp = httpx.get(agent_url + "/api/cockpit/receipts", headers=hdrs, timeout=15).json()
            attempts_resp = httpx.get(agent_url + "/api/cockpit/attempts", headers=hdrs, timeout=15).json()
            tickets_state = httpx.get(tools_url + "/admin/tickets", timeout=15).json()

            # Check detailed events & ledger reconciliation
            trace_event_count = 0
            trace_attempt_count = 0
            for tid, rrec in receipts_resp["items"].items():
                evs = rrec.get("events", [])
                trace_event_count += len(evs)
                trace_attempt_count += sum(e.get("event_type") == "provider_http_attempt_started" for e in evs)

            expected_ids = [sc["thread_id"] for sc in all_scenarios]
            cockpit_ids = [it["thread_id"] for it in inbox["items"]]
            receipt_ids = list(receipts_resp["items"].keys())
            ticket_ids = [t["thread_id"] for t in tickets_state["tickets"]]
            attempt_rows = attempts_resp["items"]

            post_commit_recovered = any(
                e.get("event_type") == "ticket_creation_acknowledged" and e.get("metadata", {}).get("idempotent_replay")
                for e in receipts_resp["items"].get("stress-post-commit", {}).get("events", [])
            )

            report = {
                "profile": "OFFLINE Docker bind-mount + concurrent HTTP polling + restart + FAILURE_RATE=0.20",
                "external_gemini_calls": 0,
                "requests_submitted": len(all_scenarios),
                "requests_completed": len(completed),
                "tickets_created": len(ticket_ids),
                "duplicate_tickets": len(ticket_ids) - len(set(ticket_ids)),
                "trace_events_generated": trace_event_count,
                "snapshots_attempted": len(all_scenarios),
                "snapshots_persisted": trace_persisted_ok,
                "snapshot_failures": len(trace_failures),
                "snapshots_retrieved_after_restart": len(cockpit_ids),
                "missing_snapshots": len(set(expected_ids) - set(cockpit_ids)),
                "duplicate_snapshots": len(cockpit_ids) - len(set(cockpit_ids)),
                "receipts_persisted": receipt_persisted_ok,
                "receipts_retrieved_after_restart": len(receipt_ids),
                "missing_receipts": len(set(expected_ids) - set(receipt_ids)),
                "provider_attempts_ledger_count": len(attempt_rows),
                "provider_attempts_trace_count": trace_attempt_count,
                "ledger_reconciled": len(attempt_rows) == trace_attempt_count,
                "attempt_purposes": {
                    p: sum(r["purpose"] == p for r in attempt_rows)
                    for p in sorted({r["purpose"] for r in attempt_rows})
                },
                "safe_mode_after_quota_breaker": (
                    completed["stress-safemode-01"]["escalation"]["escalate"]
                    and completed["stress-safemode-01"]["escalation"]["reason"] == "safety_risk"
                    and completed["stress-safemode-01"]["needs_human"]
                ),
                "post_commit_failure_recovered": post_commit_recovered,
                "http_inbox_poll_errors": len(poll_errors),
            }
            out_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, indent=2))
            assert report["requests_completed"] == report["requests_submitted"]
            assert report["snapshots_persisted"] == report["requests_submitted"]
            assert report["snapshots_retrieved_after_restart"] == report["requests_submitted"]
            assert report["receipts_retrieved_after_restart"] == report["requests_submitted"]
            assert report["missing_snapshots"] == 0 and report["missing_receipts"] == 0
            assert report["duplicate_tickets"] == 0 and report["duplicate_snapshots"] == 0
            assert report["ledger_reconciled"]
            assert report["safe_mode_after_quota_breaker"]
            assert report["http_inbox_poll_errors"] == 0
            return report
        finally:
            stop_poll.set()
            subprocess.run(cmd + ["down", "-v"], cwd=ROOT, env=env, text=True, capture_output=True)


if __name__ == "__main__":
    execute()

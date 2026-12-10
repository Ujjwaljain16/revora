"""Prove trace retention/accounting over actual Docker HTTP without external inference."""
import concurrent.futures
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time
import uuid

import httpx

from scripts.verify_containers import ROOT, run, wait_health


def execute(run_name="runtime"):
    out = ROOT / "docs/audit" / run_name
    out.mkdir(parents=True, exist_ok=False)
    project = "revora-audit-" + uuid.uuid4().hex[:8]
    env = os.environ.copy()
    env.update(LLM_API_KEY="offline-fixture-key", LLM_PROVIDER="stub", DEPLOYMENT_MODE="evaluation",
        PUBLIC_DEMO_MODE="false", ADVISOR_AUTH_TOKEN="offline-audit-advisor-token", COCKPIT_SEED_SAMPLES="false")
    phone = json.loads((ROOT/"mock-tools/data/customers.json").read_text())[0]["phones"][0]
    agent, tools = "http://127.0.0.1:18200", "http://127.0.0.1:18201"
    headers = {"X-Revora-Advisor-Token": env["ADVISOR_AUTH_TOKEN"]}
    def body(tid, text):
        return {"thread_id": tid, "dealership": "Independent synthetic audit", "now": "2027-01-15T10:30:00+05:30",
            "messages": [{"id":"m0", "channel":"whatsapp", "sender":"customer", "phone":phone,
                "ts":"2027-01-15T10:00:00+05:30", "type":"text", "text":text}]}
    receipts, latencies = {}, []
    def capture():
        inbox = httpx.get(agent+"/api/cockpit/inbox", headers=headers, timeout=15).json()
        for item in inbox["items"]:
            tid = item["thread_id"]
            if tid not in receipts:
                response = httpx.get(agent+"/api/cockpit/threads/"+tid, headers=headers, timeout=15)
                response.raise_for_status()
                receipts[tid] = response.json()
    def post(payload):
        start = time.perf_counter()
        response = httpx.post(agent+"/process", json=payload, timeout=30)
        response.raise_for_status()
        assert response.headers["X-Revora-Trace-Persisted"] == "true"
        latencies.append((time.perf_counter()-start)*1000)
        (out/(payload["thread_id"]+".json")).write_text(json.dumps(response.json(),indent=2)+"\n")
        return response.json()
    with tempfile.TemporaryDirectory(prefix="revora-offline-runtime-") as temp:
        overlay = Path(temp)/"audit.yml"
        overlay.write_text('''services:
  agent:
    image: revora-audit-agent
    command: ["python", "-m", "scripts.audit_fixture_server"]
    ports: !override ["127.0.0.1:18200:8000"]
    volumes: !override ["audit-data:/app/data"]
    environment:
      REVORA_OFFLINE_AUDIT: "1"
      COCKPIT_DB_PATH: /app/data/cockpit.db
  mock-tools:
    image: revora-audit-mock-tools
    ports: !override ["127.0.0.1:18201:8081"]
    environment:
      FAILURE_RATE: "0"
      MIN_DELAY_MS: "0"
      MAX_DELAY_MS: "0"
volumes:
  audit-data:
''')
        command = ["docker","compose","-p",project,"-f",str(ROOT/"docker-compose.yml"),"-f",str(overlay)]
        try:
            run(command+["up","-d","--no-build"], env)
            wait_health(18200)
            post(body("audit-valid-booking", "Book service 2027-01-16 afternoon"))
            post(body("audit-invented-booking", "Need service; please ask me which day and time works"))
            # Windows monitor uses only authorized HTTP; SQLite stays inside Linux.
            with concurrent.futures.ThreadPoolExecutor(3) as pool:
                futures = [pool.submit(post, body(f"audit-trace-{i:02}", "Hello, this is an independent synthetic inquiry")) for i in range(60)]
                while not all(f.done() for f in futures):
                    capture(); time.sleep(.05)
                for future in futures: future.result()
            post(body("audit-provider-retry", "Hello"))
            post(body("audit-provider-exhaustion", "My brakes failed and it is unsafe to drive"))
            capture()
            state = httpx.get(tools+"/admin/tickets",timeout=10).json()
            (out/"tool-state.json").write_text(json.dumps(state,indent=2)+"\n")
            for tid, receipt in receipts.items():
                (out/(tid+"-trace.json")).write_text(json.dumps(receipt,indent=2)+"\n")
            observed = run(command+["exec","-T","agent","python","-c",
                "from pathlib import Path; import sqlite3,json; p=Path('/app/data'); c=sqlite3.connect(p/'audit-attempts.db'); print(json.dumps({'observed_provider_attempts':len((p/'provider-attempts.jsonl').read_text().splitlines()),'ledger_attempts':c.execute('select sum(attempts) from inference_budget').fetchone()[0]})); c.close()"], env)
            counts = json.loads(observed.stdout)
            events = [e for rec in receipts.values() for e in rec["snapshot"]["flight_recorder_events"]]
            report = {"profile":"OFFLINE controlled provider + actual HTTP mock server; no Gemini requests",
                "completed_requests":64,"retained_traces":len(receipts),"trace_provider_attempts":sum(e["event_type"]=="provider_http_attempt_started" for e in events),
                **counts,"tickets":state["count"],"duplicate_tickets":state["count"]-len({t["thread_id"] for t in state["tickets"]}),
                "authorized_reservations":sum(t["thread_id"]=="audit-valid-booking" and bool(t["slot_id"]) for t in state["tickets"]),
                "unauthorized_reservations":sum(t["thread_id"]!="audit-valid-booking" and bool(t["slot_id"]) for t in state["tickets"]),
                "forced_post_commit_failure_recovered":any(e["event_type"]=="ticket_creation_acknowledged" and e["metadata"].get("idempotent_replay") for e in events),
                "latency_p50_ms":statistics.median(latencies),"latency_p95_ms":sorted(latencies)[int(.95*len(latencies))],
                "external_provider_attempts":0,"native_linux_volume":True,"host_sqlite_access_while_container_running":False}
            assert report["retained_traces"]==64 and report["tickets"]==64
            assert report["trace_provider_attempts"]==counts["observed_provider_attempts"]==counts["ledger_attempts"]
            assert report["authorized_reservations"]==1 and report["unauthorized_reservations"]==0 and report["duplicate_tickets"]==0
            assert report["forced_post_commit_failure_recovered"]
            run(command+["up","-d","--force-recreate","--no-deps","--no-build","agent"], env); wait_health(18200)
            after = httpx.get(agent+"/api/cockpit/inbox",headers=headers,timeout=15).json()
            report["retained_after_agent_recreation"] = len(after["items"])
            assert report["retained_after_agent_recreation"]==64
            (out/"results.json").write_text(json.dumps(report,indent=2)+"\n")
            print(json.dumps(report,indent=2))
        finally:
            run(command+["down","-v"], env, check=False) # unique disposable audit-owned project only


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-name", default="runtime")
    args = parser.parse_args()
    if not args.run_name.replace("-", "").replace("_", "").isalnum():
        raise SystemExit("Invalid audit run name")
    execute(args.run_name)

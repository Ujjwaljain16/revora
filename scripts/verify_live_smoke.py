"""At most TWO real provider HTTP attempts in isolated localhost-only Docker containers.

This is a synthetic smoke test, never a benchmark or official evaluation.
"""
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import uuid

import httpx

from agent.config import Settings
from agent.schema_validator import OfficialSchemaValidator
from scripts.verify_containers import ROOT, OUT, run, wait_health


def verify():
    cfg = Settings()
    if cfg.llm_provider != "gemini" or not cfg.llm_api_key:
        return {"status":"not_run", "reason":"No configured Gemini credentials"}
    env = os.environ.copy()
    env.update(LLM_PROVIDER=cfg.llm_provider, LLM_MODEL=cfg.llm_model, LLM_API_KEY=cfg.llm_api_key,
        DEPLOYMENT_MODE="public_demo", PUBLIC_DEMO_MODE="true", LLM_MAX_RETRIES="0",
        PROCESS_AUTH_TOKEN=secrets.token_hex(24), ADVISOR_AUTH_TOKEN=secrets.token_hex(24),
        COCKPIT_SIM_GLOBAL_DAILY_LLM_CAP="2", COCKPIT_SIM_REVIEWER_RESERVE_CALLS="0")
    with tempfile.TemporaryDirectory() as temporary:
        override = Path(temporary) / "smoke.yml"
        override.write_text('''services:
  agent:
    image: revora-audit-agent
    ports: !override ["127.0.0.1:18084:8000"]
  mock-tools:
    image: revora-audit-mock-tools
    ports: !reset []
    environment:
      FAILURE_RATE: "0"
      MIN_DELAY_MS: "0"
      MAX_DELAY_MS: "0"
''', encoding="utf-8")
        command = ["docker", "compose", "-p", "revora-audit-smoke-"+uuid.uuid4().hex[:8], "-f", "docker-compose.yml", "-f", str(override)]
        runs = []
        validator = OfficialSchemaValidator(ROOT / "schema")
        try:
            run(command + ["up", "-d", "--no-build"], env)
            wait_health(18084)
            customer = json.loads((ROOT / "mock-tools/data/customers.json").read_text(encoding="utf-8"))[0]
            texts = [f"Please book service for {customer['vehicles'][0]['reg_number']} on 2027-01-16 afternoon.",
                     "My brakes have failed and it is unsafe to drive. Please help urgently."]
            with httpx.Client(base_url="http://127.0.0.1:18084", timeout=115) as client:
                for index, text in enumerate(texts):
                    body = dict(thread_id=f"LIVE_SMOKE_{index}", dealership="Sharma Motors Service", now="2027-01-15T10:00:00+05:30",
                        messages=[dict(id="m1", channel="whatsapp", sender="customer", phone=customer["phones"][0],
                            ts="2027-01-15T10:00:00+05:30", type="text", text=text)])
                    response = client.post("/process", json=body, headers={"X-Revora-Eval-Token":env["PROCESS_AUTH_TOKEN"]})
                    response.raise_for_status()
                    ticket = response.json()
                    validator.validate_ticket(ticket)
                    if response.headers.get("X-Revora-Trace-Persisted") != "true":
                        raise RuntimeError("Live smoke trace was not retained")
                    record = client.get(f"/api/cockpit/threads/LIVE_SMOKE_{index}", headers={"X-Revora-Advisor-Token":env["ADVISOR_AUTH_TOKEN"]}).json()
                    safe = record["snapshot"]["safe_mode"]["active"]
                    (OUT / f"live-smoke-receipt-{index}.json").write_text(json.dumps(record,indent=2),encoding="utf-8")
                    result = {"case":"booking" if index == 0 else "escalation", "llm_calls":ticket["usage"]["llm_calls"],
                        "safe_mode":safe, "booking_status":ticket["booking"]["status"], "escalation":ticket["escalation"]}
                    result["usage"] = ticket["usage"]
                    result["provider_http_attempts"] = sum(e["event_type"] == "provider_http_attempt_started" for e in record["snapshot"]["flight_recorder_events"])
                    if safe:
                        reason = record["snapshot"]["safe_mode"]["reason"] or "unknown"
                        result["failure_category"] = reason.split(":",1)[0]  # no provider response body/secrets
                    runs.append(result)
                    if safe: break  # no speculative retries after provider exhaustion/failure
            tool_receipt = run(command + ["exec","-T","mock-tools","python","-c",
                "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8081/admin/tickets').read().decode())"],env)
            state = json.loads(tool_receipt.stdout)
            (OUT / "live-smoke-tool-state.json").write_text(json.dumps(state,indent=2),encoding="utf-8")
            passed = len(runs) == 2 and not any(r["safe_mode"] for r in runs)
            passed = passed and runs[0]["booking_status"] == "booked" and runs[1]["escalation"]["reason"] == "safety_risk"
            passed = passed and len(state["tickets"]) == 2 and sum(bool(t["slot_id"]) for t in state["tickets"]) == 1
            return {"status":"passed" if passed else "blocked", "provider":cfg.llm_provider, "model":cfg.llm_model,
                    "maximum_provider_attempts":2, "runs":runs}
        finally:
            run(command + ["down", "--volumes"], env, check=False)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=OUT)
    OUT = parser.parse_args().out_dir
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "live-smoke.json").exists():
        raise SystemExit("Smoke result exists; preserve it and choose a fresh --out-dir")
    result = verify()
    (OUT / "live-smoke.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))

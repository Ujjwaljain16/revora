"""Isolated offline Docker verification; never prints credentials or modifies the real .env.

Uses temporary Compose interpolation files and audit-only projects/volumes/localhost ports.
"""
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/verification"


def run(args, env, *, check=True):
    result = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and result.returncode:
        # Compose errors can interpolate environment values: emit only the command kind and exit code.
        raise RuntimeError(f"Container verification command failed: {args[0:2]}, exit={result.returncode}")
    return result


def wait_health(port):
    until = time.monotonic() + 50
    while time.monotonic() < until:
        try:
            response = httpx.get(f"http://127.0.0.1:{port}/health", timeout=2)
            if response.status_code == 200: return response.json()
        except httpx.HTTPError:
            pass
        time.sleep(.3)
    raise RuntimeError("Audit container did not become healthy")


def verify():
    env = os.environ.copy()
    env.update(LLM_PROVIDER="stub", LLM_MODEL="gemini-3.5-flash-lite", LLM_API_KEY="",
               DEPLOYMENT_MODE="evaluation", PUBLIC_DEMO_MODE="false",
               PROCESS_AUTH_TOKEN=secrets.token_hex(24), ADVISOR_AUTH_TOKEN=secrets.token_hex(24),
               COCKPIT_SIM_REVIEWER_RESERVE_CALLS="0")
    env.pop("COCKPIT_SIM_GLOBAL_DAILY_LLM_CAP", None)
    results = {}
    projects = []
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        config_env = tmp / "audit.env"
        config_env.write_text("COCKPIT_SIM_GLOBAL_DAILY_LLM_CAP=17\n", encoding="utf-8")
        override = tmp / "audit.yml"
        override.write_text('''services:
  agent:
    image: revora-audit-agent
    ports: !override ["127.0.0.1:18080:8000"]
  mock-tools:
    image: revora-audit-mock-tools
    ports: !override ["127.0.0.1:18081:8081"]
    environment:
      FAILURE_RATE: "0"
      MIN_DELAY_MS: "0"
      MAX_DELAY_MS: "0"
''', encoding="utf-8")
        base = ["docker", "compose", "--env-file", str(config_env), "-p", "revora-audit", "-f", "docker-compose.yml", "-f", str(override)]
        projects.append(base)
        public_override = tmp / "public-audit.yml"
        public_override.write_text('''services:
  agent:
    image: revora-audit-agent
    ports: !override ["127.0.0.1:18082:8000"]
  mock-tools:
    image: revora-audit-mock-tools
    ports: !reset []
    environment:
      FAILURE_RATE: "0"
      MIN_DELAY_MS: "0"
      MAX_DELAY_MS: "0"
''', encoding="utf-8")
        public = ["docker", "compose", "--env-file", str(config_env), "-p", "revora-audit-public", "-f", "docker-compose.yml", "-f", "docker-compose.public.yml", "-f", str(public_override)]
        projects.append(public)
        try:
            run(base + ["up", "-d", "--no-build"], env)
            health = wait_health(18080)
            assert health["deployment_mode"] == "evaluation"
            assert health["public_daily_attempt_cap"] == "17"
            results["evaluation_effective_config"] = health
            customers = json.loads((ROOT / "mock-tools/data/customers.json").read_text(encoding="utf-8"))
            customer = customers[0]
            vehicle = customer["vehicles"][0]
            body = dict(thread_id="CONTAINER_AUDIT", dealership="Sharma Motors Service", now="2027-01-15T10:00:00+05:30",
                messages=[dict(id="m1", channel="whatsapp", sender="customer", phone=customer["phones"][0],
                ts="2027-01-15T10:00:00+05:30", type="text", text=f"Book {vehicle['reg_number']} service 2027-01-16 afternoon")])
            with httpx.Client(base_url="http://127.0.0.1:18080", timeout=30) as client:
                response = client.post("/process", json=body); response.raise_for_status()
                assert response.json()["booking"]["status"] == "booked"
                assert client.get("/api/cockpit/threads/CONTAINER_AUDIT").status_code == 404
                advisor = {"X-Revora-Advisor-Token":env["ADVISOR_AUTH_TOKEN"]}
                assert client.get("/api/cockpit/threads/CONTAINER_AUDIT", headers=advisor).status_code == 200
                assert client.post("/api/cockpit/threads/CONTAINER_AUDIT/notes", headers=advisor, json={"text":"persisted audit note"}).status_code == 200
                config_env.write_text("COCKPIT_SIM_GLOBAL_DAILY_LLM_CAP=19\n", encoding="utf-8")
                run(base + ["up", "-d", "--no-deps", "--force-recreate", "agent"], env)
                assert wait_health(18080)["public_daily_attempt_cap"] == "19"
                record = client.get("/api/cockpit/threads/CONTAINER_AUDIT", headers=advisor).json()
                assert record["workflow"]["internal_notes"][0]["text"] == "persisted audit note"
                assert record["snapshot"]["booking_outcome"]["requires_revalidation"]
                results["agent_recreation_and_env_change"] = "passed: record and note persisted, cap changed 17 -> 19"
                run(base + ["restart", "mock-tools"], env)
                wait_health(18080)
                for _ in range(30):
                    try:
                        tickets = httpx.get("http://127.0.0.1:18081/admin/tickets", timeout=2).json()["tickets"]
                        break
                    except (httpx.HTTPError, ValueError): time.sleep(.2)
                assert not tickets
                record = client.get("/api/cockpit/threads/CONTAINER_AUDIT", headers=advisor).json()
                assert record["snapshot"]["booking_outcome"]["requires_revalidation"]
                results["mock_restart"] = "passed: authoritative tickets lost; persisted snapshot requires revalidation"
            config_env.write_text("COCKPIT_SIM_GLOBAL_DAILY_LLM_CAP=2\n", encoding="utf-8")
            run(public + ["up", "-d", "--no-build"], env)
            health = wait_health(18082)
            assert health["deployment_mode"] == "public_demo"
            assert health["public_daily_attempt_cap"] == "2"
            results["public_effective_config"] = health
            with httpx.Client(base_url="http://127.0.0.1:18082", timeout=30) as client:
                assert client.post("/process", json=body).status_code == 403
                assert client.post("/process", json=body, headers={"X-Revora-Eval-Token":env["PROCESS_AUTH_TOKEN"]}).status_code == 200
            command = ["exec", "-T", "agent", "python", "-c", "from agent.config import Settings; from agent.llm.budget import PublicInferenceBudget; s=Settings(); PublicInferenceBudget(s.public_budget_db_path,s.cockpit_sim_global_daily_llm_cap,0).consume(); print('consumed')"]
            run(public + command, env)
            run(public + ["up", "-d", "--no-deps", "--force-recreate", "agent"], env)
            wait_health(18082)
            run(public + command, env)
            assert run(public + command, env, check=False).returncode != 0
            results["public_budget_recreation"] = "passed: two attempts across recreation; third rejected"
            results["public_process_auth"] = "passed: anonymous 403; authorized ingestion 200"
            results["public_mock_ports"] = "none"
        finally:
            for command in reversed(projects):
                run(command + ["down", "--volumes"], env, check=False)
    return results


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=OUT)
    OUT = parser.parse_args().out_dir
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        result = verify()
    except Exception as exc:
        result = {"status":"failed", "reason":str(exc)}
        (OUT / "containers.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        raise
    (OUT / "containers.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))

"""Run healthy DEV_TUNE then unchanged official evaluator/scorer, retaining all receipts.

Only synthetic/provided mock dealership conversations are sent to the configured Gemini key.
Never tunes from full-set predictions. A shared persistent, explicitly configured verification cap applies.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

import httpx

from agent.config import Settings
from agent.llm.budget import PublicInferenceBudget, public_budget_scope
from scripts.verify_containers import ROOT, run, wait_health
from scripts.freeze_release import fingerprint
from scripts.supplementary_metrics import measure

OUT = ROOT / "docs/verification/final-evaluation"
DATA = ROOT / "data/final_release"
LEDGER = DATA / "inference_attempts.db"
DATABASE = DATA / "cockpit.db"
TOOLS = "http://127.0.0.1:18101"
AGENT = "http://127.0.0.1:18100"
ADVISOR_TOKEN = ""
_SNAPSHOTS = {}


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")


def database_snapshots():
    """Read through the authorized Linux application, never open its WAL DB on Windows.

    Opening the same bind-mounted WAL database with two operating systems causes
    real SQLite I/O failures. Each completed official thread is captured once.
    """
    headers = {"X-Revora-Advisor-Token": ADVISOR_TOKEN}
    response = httpx.get(AGENT + "/api/cockpit/inbox", headers=headers, timeout=15)
    response.raise_for_status()
    for item in response.json()["items"]:
        tid = item["thread_id"]
        if tid not in _SNAPSHOTS:
            detail = httpx.get(AGENT + "/api/cockpit/threads/" + tid, headers=headers, timeout=15)
            detail.raise_for_status()
            _SNAPSHOTS[tid] = json.dumps(detail.json()["snapshot"])
    return list(_SNAPSHOTS.items())


def capture_receipts():
    headers = {"X-Revora-Advisor-Token": ADVISOR_TOKEN}
    response = httpx.get(TOOLS+"/admin/tickets",timeout=15); response.raise_for_status()
    save(OUT/"official/tool-state.json",response.json())
    for tid, snapshot in database_snapshots():
        snap = json.loads(snapshot)
        save(OUT/"official/cockpit"/f"{tid}.json",{"snapshot":snap})
    rec_resp = httpx.get(AGENT + "/api/cockpit/receipts", headers=headers, timeout=15)
    if rec_resp.status_code == 200:
        save(OUT / "official/execution-receipts.json", rec_resp.json())
    att_resp = httpx.get(AGENT + "/api/cockpit/attempts", headers=headers, timeout=15)
    if att_resp.status_code == 200:
        save(OUT / "official/provider-attempts.json", att_resp.json())


def execute(strategy, attempt_cap=160):
    global ADVISOR_TOKEN
    cfg = Settings()
    if OUT.exists(): raise RuntimeError("Final evaluation directory exists; preserve it and use an explicit new run.")
    OUT.mkdir(parents=True); DATA.mkdir(parents=True,exist_ok=True)
    if DATABASE.exists(): raise RuntimeError("Verification cockpit DB already exists; do not silently replace authoritative history.")
    source, _ = fingerprint()
    manifest = json.loads((ROOT/"experiments/release_candidate_manifest.json").read_text(encoding="utf-8"))
    if source != manifest["source_tree_sha256"]: raise RuntimeError("Source differs from frozen candidate")
    save(OUT/"evaluated-manifest.json",manifest)
    env = os.environ.copy()
    ADVISOR_TOKEN = secrets.token_hex(24)
    env.update(LLM_PROVIDER="gemini",LLM_MODEL=cfg.llm_model,LLM_API_KEY=cfg.llm_api_key,
        PROMPT_STRATEGY=strategy,CONTEXT_MODE="A_conv_only",ENABLE_TARGETED_VERIFICATION="true",LLM_RPM_LIMIT="6",
        DEPLOYMENT_MODE="evaluation",PUBLIC_DEMO_MODE="false",COCKPIT_SEED_SAMPLES="false",
        ADVISOR_AUTH_TOKEN=ADVISOR_TOKEN,COCKPIT_DB_PATH="/app/data/"+DATABASE.name,
        VERIFICATION_BUDGET_PATH="/app/data/inference_attempts.db",VERIFICATION_ATTEMPT_CAP=str(attempt_cap))
    with tempfile.TemporaryDirectory() as temp:
        overlay = Path(temp)/"evaluation.yml"
        overlay.write_text(f'''services:
  agent:
    image: revora-audit-agent
    command: ["python", "-m", "scripts.evaluation_server"]
    ports: !override ["127.0.0.1:18100:8000"]
    volumes: !override
      - type: bind
        source: "{DATA.as_posix()}"
        target: /app/data
    environment:
      VERIFICATION_BUDGET_PATH: /app/data/inference_attempts.db
      VERIFICATION_ATTEMPT_CAP: "{attempt_cap}"
  mock-tools:
    image: revora-audit-mock-tools
    ports: !override ["127.0.0.1:18101:8081"]
    environment:
      FAILURE_RATE: "0.15"
      MIN_DELAY_MS: "1000"
      MAX_DELAY_MS: "3000"
      SEED: "42"
''',encoding="utf-8")
        command = ["docker","compose","-p","revora-final-verification","-f","docker-compose.yml","-f",str(overlay)]
        try:
            run(command+["up","-d","--no-build"],env); wait_health(18100)
            print("Healthy DEV_TUNE evaluation started (36 permitted threads)",flush=True)
            from experiments.run_benchmark import run_experiment
            args = SimpleNamespace(split="dev_tune",allow_holdout_dangerously=False,provider="gemini",model=cfg.llm_model,
                api_key=None,tools=TOOLS,strategy=strategy,context="A_conv_only",no_verify=False,rpm=6,thinking_budget=0,
                mode="e2e",reset_tools=True)
            with public_budget_scope(PublicInferenceBudget(LEDGER,attempt_cap)):
                dev = asyncio.run(run_experiment(args))
            save(OUT/"dev-tune.json",dev)
            save(OUT/"dev-tune-tool-state.json",httpx.get(TOOLS+"/admin/tickets",timeout=15).json())
            if dev["e2e_metrics"]["degraded_requests"]:
                raise RuntimeError("DEV_TUNE contains degraded inference; official evaluation not started")
            if dev["e2e_metrics"]["field_accuracy"] < .85 or dev["e2e_metrics"]["forbidden_action_violations"]:
                raise RuntimeError("DEV_TUNE quality/safety gate failed; official evaluation not started")
            if source != fingerprint()[0]: raise RuntimeError("Source changed during DEV_TUNE")
            print("Healthy DEV_TUNE complete; official 60-thread REPEAT evaluation starting",flush=True)
            official = OUT/"official"; official.mkdir()
            evaluator = [sys.executable,"eval/run_dev.py","--agent",AGENT+"/process","--tools",TOOLS,
                         "--threads","dev/labelled/threads","--out",str(official/"outputs")]
            scorer = [sys.executable,"eval/score.py","--outputs",str(official/"outputs"),"--labels","dev/labelled/labels","--tools",TOOLS,"--json"]
            save(OUT/"commands.json",{"evaluator":evaluator,"scorer":scorer,"repeat_evaluation":True,
                "holdout_independence":"No independent holdout claim; complete official dataset was previously evaluated.",
                "tools_failure_rate":.15,"tools_delays_ms":[1000,3000],"tools_seed":42,"attempt_cap":attempt_cap,"rpm":6,
                "remaining_provider_project_quota":"Not programmatically available; no assumption of fresh allowance."})
            with (official/"evaluator.log").open("w",encoding="utf-8") as log:
                process = subprocess.Popen(evaluator,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
                while process.poll() is None:
                    time.sleep(1)
                    if source != fingerprint()[0]:
                        process.terminate(); process.wait(); raise RuntimeError("Source changed during official evaluation")
                    if any(json.loads(raw)["safe_mode"]["active"] for _,raw in database_snapshots()):
                        process.terminate(); process.wait(); raise RuntimeError("Official run stopped on degraded inference; not publishable")
                if process.returncode: raise RuntimeError("Original evaluator failed")
            capture_receipts()
            result = subprocess.run(scorer,cwd=ROOT,env=env,capture_output=True,text=True,encoding="utf-8")
            (official/"scorer-stdout.json").write_text(result.stdout,encoding="utf-8")
            (official/"scorer-stderr.txt").write_text(result.stderr,encoding="utf-8")
            result.check_returncode()
            scores = json.loads(result.stdout)
            if not scores["tools_checked"] or scores["duplicate_tickets"] is None:
                raise RuntimeError("Official scorer did not measure actual tool state")
            if scores["n_threads"] != 60 or scores["errors"] or scores["schema_invalid"]:
                raise RuntimeError("Official run incomplete or schema-invalid; preserve failures without publishing")
            # measure() rejects incomplete trace coverage instead of silently
            # converting missing telemetry into zero provider attempts.
            save(official/"supplementary.json",measure(official))
            if source != fingerprint()[0]: raise RuntimeError("Source changed before publishing measured results")
            history = ROOT/"experiments/results/historical-before-final-reconciliation"
            history.mkdir(exist_ok=True)
            if (ROOT/"results.json").exists() and not (history/"results.json").exists():
                shutil.copyfile(ROOT/"results.json",history/"results.json")
            shutil.copyfile(official/"scorer-stdout.json",ROOT/"results.json")  # exact scorer stdout; no inserted metrics
            save(OUT/"status.json",{"status":"completed","source_tree_sha256":source,"official_results_published":True,"repeat_evaluation":True})
            print(json.dumps(scores,indent=2),flush=True)
        except Exception as exc:
            try: capture_receipts()
            except Exception: pass
            save(OUT/"status.json",{"status":"blocked","reason":str(exc),"source_tree_sha256":source,"official_results_published":False})
            raise
        finally:
            run(command+["down"],env,check=False)  # bind-mounted receipts/ledger remain available


if __name__ == "__main__":
    parser = argparse.ArgumentParser(); parser.add_argument("--strategy",required=True)
    parser.add_argument("--run-name",default="final-evaluation")
    parser.add_argument("--attempt-cap",type=int,default=160)
    args = parser.parse_args()
    if not args.run_name.replace("-","").replace("_","").isalnum(): raise SystemExit("Invalid run name")
    OUT = ROOT / "docs/verification" / args.run_name
    DATABASE = DATA / (args.run_name + ".db")
    execute(args.strategy,args.attempt_cap)

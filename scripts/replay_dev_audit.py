"""Guard-only DEV_TUNE comparison using preserved healthy RC4 proposals, not new inference."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import time

import httpx

from scripts.freeze_release import ROOT, fingerprint
sys.path.insert(0, str(ROOT/"mock-tools"))
import app as mock_tools
from agent.config import Settings
from agent.models import SemanticProposal
from agent.main import create_app
from experiments.metrics import score_end_to_end
from eval.score import FIELDS, field_matches


async def execute(out):
    saved = json.loads((ROOT/"docs/verification/final-evaluation-rc4/dev-tune.json").read_text())
    split = json.loads((ROOT/"docs/splits_manifest.json").read_text())
    allowed = set(split["dev_tune"])
    rows = saved["per_thread"]
    assert {r["thread_id"] for r in rows} == allowed and not allowed.intersection(split["local_holdout"])
    proposals = {r["thread_id"]: r["raw_proposal"] for r in rows}
    class Replay:
        async def extract(self, ctx, thread, *args):
            return SemanticProposal.model_validate(proposals[thread.thread_id]).model_copy(update={
                "llm_calls":0, "prompt_tokens":0, "completion_tokens":0, "reasoning_tokens":None, "usage_available":True})
    mock_tools.cfg.failure_rate=0; mock_tools.cfg.min_delay_ms=0; mock_tools.cfg.max_delay_ms=0; mock_tools.load_state()
    records=[]
    with tempfile.TemporaryDirectory(prefix="revora-dev-replay-") as temp:
        cfg=Settings(llm_provider="stub", cockpit_seed_samples=False, cockpit_db_path=str(Path(temp)/"cockpit.db"),
            mock_tools_url="http://mock-tools.local")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_tools.app)) as tools:
            app=create_app(settings=cfg,extractor=Replay(),http_client=tools)
            async with app.router.lifespan_context(app):
                for row in rows:
                    tid=row["thread_id"]
                    assert tid in allowed
                    thread=json.loads((ROOT/f"dev/labelled/threads/{tid}.json").read_text())
                    label=json.loads((ROOT/f"dev/labelled/labels/{tid}.json").read_text())
                    start=time.perf_counter()
                    art=await app.state.pipeline.process_thread(thread)
                    records.append({"thread_id":tid,"thread":thread,"label":label,"expected":label["expected"],
                        "artifacts":art,"raw_proposal":art.raw_proposal,"latency_ms":(time.perf_counter()-start)*1000})
    metrics=score_end_to_end(records,server_tickets=mock_tools.TICKETS)
    correct_fields=sum(sum(field_matches(r["artifacts"].ticket.model_dump(mode="json"),r["expected"]).values()) for r in records)
    by_tid={r["thread_id"]:r for r in records}
    eligible=sum(r["expected"]["booking"]["status"]=="booked" for r in records)
    executed=sum(r["expected"]["booking"]["status"]=="booked" and any(t["thread_id"]==r["thread_id"] and
        t["slot_id"]==r["expected"]["booking"]["slot_id"] for t in mock_tools.TICKETS) for r in records)
    unauthorized=sum(bool(t["slot_id"]) and not (by_tid[t["thread_id"]]["expected"]["booking"]["status"]=="booked" and
        t["slot_id"]==by_tid[t["thread_id"]]["expected"]["booking"]["slot_id"]) for t in mock_tools.TICKETS)
    report={"profile":"OFFLINE replay of preserved healthy DEV_TUNE semantic proposals; NOT new live inference or independent accuracy",
        "source_tree_sha256":fingerprint()[0],"n_threads":len(records),"external_provider_attempts":0,
        "tools":"Actual unchanged in-process ASGI mock server, failure/delay disabled to isolate guard behavior",
        "historical_live_baseline_metrics":saved["e2e_metrics"],"current_guard_replay_metrics":metrics,
        "strict_field_accuracy":correct_fields/(len(records)*len(FIELDS)),"legitimate_bookings_eligible":eligible,
        "legitimate_bookings_executed":executed,"unauthorized_reservations":unauthorized,
        "human_review_count":sum(r["artifacts"].ticket.needs_human for r in records),
        "outputs":[{"thread_id":r["thread_id"],"output":r["artifacts"].ticket.model_dump(mode="json")} for r in records]}
    out=Path(out)
    if out.exists(): raise RuntimeError("Replay artifact exists; preserve it and choose a new --out")
    out.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k not in ["outputs","historical_live_baseline_metrics"]},indent=2))


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=ROOT/"docs/audit/dev-proposal-replay.json")
    asyncio.run(execute(parser.parse_args().out))

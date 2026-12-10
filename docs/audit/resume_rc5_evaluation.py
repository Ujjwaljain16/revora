"""Resume DEV with healthy same-source proposals; official 60 threads stay fresh.

No model/label/scorer changes. The persistent cumulative 128-attempt ledger is
retained, including the first 29 attempts. The user configured the updated key.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from agent.models import SemanticProposal
from scripts.freeze_release import fingerprint
from experiments import run_benchmark as benchmark
from scripts import final_evaluation as final

PREVIOUS = ROOT / "docs/verification/final-evaluation-rc5-repeat"
RUN = ROOT / "docs/verification/final-evaluation-rc5-resumed"


def main():
    if RUN.exists():
        raise RuntimeError("Preserve existing resumed run; do not overwrite")
    prior = json.loads((PREVIOUS / "dev-tune.json").read_text(encoding="utf-8"))
    manifest = json.loads((PREVIOUS / "evaluated-manifest.json").read_text(encoding="utf-8"))
    assert fingerprint()[0] == manifest["source_tree_sha256"]
    assert not subprocess.check_output(["git", "diff", "--name-only", "5c40667", "--", "dev", "schema", "eval", "mock-tools"], cwd=ROOT).strip()
    cache = {r["thread_id"]: r["raw_proposal"] for r in prior["per_thread"]
             if r["raw_proposal"] and not r["raw_proposal"].get("inference_error")
             and not r["raw_proposal"].get("is_stub") and r["raw_proposal"].get("llm_calls", 0) > 0}
    assert len(cache) == 28
    original_builder = benchmark.build_semantic_extractor
    original_run = benchmark.run_experiment

    def build(settings, client):
        underlying = original_builder(settings, client)

        class ResumeExtractor:
            async def extract(self, ctx, thread, *args):
                if thread.thread_id not in cache:
                    return await underlying.extract(ctx, thread, *args)
                ctx.record("healthy_semantic_proposal_reused", stage="semantic_extraction", outcome="cached",
                           metadata={"source_run": PREVIOUS.name, "source_tree_sha256": manifest["source_tree_sha256"],
                                     "new_provider_calls": 0})
                return SemanticProposal.model_validate(cache[thread.thread_id]).model_copy(update={
                    "llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
                    "reasoning_tokens": None, "usage_available": True})

        return ResumeExtractor()

    async def resumed_run(args):
        result = await original_run(args)
        result["resume_provenance"] = {
            "profile": "28 healthy RC5 proposals reused; 8 unfinished DEV cases inferred fresh; all actual tools rerun",
            "previous_run": PREVIOUS.relative_to(ROOT).as_posix(),
            "previous_bundle_sha256": hashlib.sha256((PREVIOUS / "dev-tune.json").read_bytes()).hexdigest(),
            "previous_attempts_charged": 29, "cached_healthy_proposals": len(cache),
            "fresh_dev_cases": 36 - len(cache), "cumulative_attempt_cap": 128,
            "official_stage": "All 60 threads use normal fresh inference; no DEV cache injected into agent container",
            "usage_scope": "Current DEV usage counts only new calls; prior 28 successful calls retained in previous run",
            "source_tree_sha256": manifest["source_tree_sha256"]}
        return result

    benchmark.build_semantic_extractor = build
    benchmark.run_experiment = resumed_run
    final.OUT = RUN
    final.DATABASE = final.DATA / "final-evaluation-rc5-resumed.db"
    final.execute("direct_v6_compact", attempt_cap=128)


if __name__ == "__main__":
    main()

"""Fingerprint the corrected working-tree candidate without committing or running evaluation."""
import hashlib
import json
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
import subprocess

from agent.config import Settings
from agent.llm.prompts import get_prompt_spec

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "experiments/release_candidate_manifest.json"


def fingerprint():
    paths = []
    for area in ["agent", "frontend", "scripts", "tests", "schema", "mock-tools", "eval", "deploy"]:
        paths.extend(p for p in (ROOT / area).rglob("*") if p.is_file() and p.suffix in {".py", ".ts", ".tsx", ".css", ".json", ".html", ".svg", ".png"}
                     and not any(part in {"__pycache__", "static", "node_modules", "outputs"} for part in p.relative_to(ROOT).parts))
    paths.extend(ROOT / p for p in ["docker-compose.yml", "docker-compose.public.yml", "agent/Dockerfile", "agent/requirements.txt",
                                    "frontend/package.json", "frontend/package-lock.json", "frontend/vite.config.ts", ".dockerignore", ".env.example", ".gitignore", ".gitattributes",
                                    "requirements-dev.txt", "mock-tools/Dockerfile", "mock-tools/requirements.txt", "eval/requirements.txt",
                                    "experiments/run_benchmark.py", "experiments/metrics.py", "experiments/error_attribution.py", "docs/splits_manifest.json"])
    paths.extend(ROOT / p for p in ["Dockerfile.render", "render.yaml"] if (ROOT / p).exists())
    records = {p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(set(paths))}
    digest = hashlib.sha256(json.dumps(records, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return digest, records


if __name__ == "__main__":
    digest, files = fingerprint()
    import sys
    if "--verify" in sys.argv:
        saved = json.loads(MANIFEST.read_text(encoding="utf-8"))
        assert digest == saved["source_tree_sha256"], "Frozen source tree changed"
        print(f"Frozen source verified: {digest}")
    else:
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("--candidate", default="revora-release-rc5-audit")
        parser.add_argument("--attempt-cap",type=int,default=2)
        args = parser.parse_args()
        previous = json.loads(MANIFEST.read_text(encoding="utf-8"))
        audit_baseline = ROOT / "docs/audit/baseline-release-manifest.json"
        audit_baseline.parent.mkdir(parents=True, exist_ok=True)
        if not audit_baseline.exists(): audit_baseline.write_bytes(MANIFEST.read_bytes())
        original = ROOT / "docs/verification/release-manifest-before.json"
        if not original.exists(): original.write_bytes(MANIFEST.read_bytes())
        parent = ROOT / "docs/verification/rc2-manifest.json"
        if not parent.exists(): parent.write_bytes(MANIFEST.read_bytes())
        cfg = Settings()
        _, semantic_schema, prompt = get_prompt_spec(cfg.prompt_strategy)
        manifest = {
            "release_candidate":args.candidate, "frozen_at_utc":datetime.now(timezone.utc).isoformat(),
            "parent_candidate":previous.get("parent_candidate") if previous["release_candidate"] == args.candidate else previous["release_candidate"],
            "parent_source_sha256":previous.get("parent_source_sha256") if previous["release_candidate"] == args.candidate else previous["source_tree_sha256"],
            "git_base_revision":subprocess.check_output(["git","rev-parse","HEAD"], cwd=ROOT, text=True).strip(),
            "source_tree_sha256":digest, "source_files_hashed":len(files), "source_file_hashes":files,
            "provider":cfg.llm_provider, "model":cfg.llm_model, "prompt_strategy":cfg.prompt_strategy,
            "prompt_version_hash":prompt, "semantic_schema":"CompactDirectV4Schema", "context_mode":cfg.context_mode,
            "semantic_schema_sha256":hashlib.sha256(json.dumps(semantic_schema, sort_keys=True).encode()).hexdigest(),
            "tested_dependency_versions":{name:version(name) for name in ["fastapi","starlette","pydantic","httpx","uvicorn","jsonschema"]},
            "enable_targeted_verification":cfg.enable_targeted_verification,
            "booking_authorization":"positive customer-turn date and window support, active corrections, accepted singular proposals; unresolved cases abstain",
            "human_review_policy":"semantic OR identity OR unresolved temporal/authorization OR commit/tool uncertainty; independent temporal resolution recorded",
            "reservation_replay":"preserve acknowledged slot; requested change awaiting_customer + needs_human; no replacement ticket",
            "deadline":{"request_deadline_s":cfg.request_deadline_s,"commit_reserve_s":cfg.commit_reserve_s,"slot_check_reserve_s":cfg.slot_check_reserve_s,"includes_lock_wait":True},
            "public_security":{"deployment_mode":"explicit public_demo overlay; evaluation binds localhost", "startup":"fail closed without distinct process/advisor credentials",
                "advisor_sessions":"8h HttpOnly signed cookie; Secure in public mode; strict SameSite", "daily_budget":"UTC calendar day; atomic persistent SQLite consumption before every provider HTTP attempt",
                "default_daily_attempt_cap":cfg.cockpit_sim_global_daily_llm_cap, "reviewer_reserve":cfg.cockpit_sim_reviewer_reserve_calls,
                "supported_topology":"one deployment host, all agent workers share durable SQLite ledger"},
            "persistence":"named /app/data volume for cockpit and budget; mock reservations remain volatile; stored reservation snapshots require revalidation",
            "unknown_commit_recovery":"Durable original payload journal; identical retries reuse payload/key; changed unresolved operations stop for advisor reconciliation without a POST",
            "trace_verification":"Authenticated HTTP collection + append-only JsonlExecutionReceiptSink (decoupled from UI retention pruning) + SQLite AttemptLedger; incomplete traces block supplementary usage publication via completeness gate",
            "verification_artifacts":"docs/verification", "starter_kit_unmodified":True,
            "evaluation_configuration":{"strategy":cfg.prompt_strategy,"context":"A_conv_only","targeted_verification":True,"rpm":6,
                "tools_failure_rate":0.15,"tools_delay_ms":[1000,3000],"tools_seed":42,"verification_attempt_ceiling":args.attempt_cap,
                "full_set_policy":"No official or locked-holdout evaluation during independent audit. Historical RC4 results preserved."},
            "holdout":"No individual holdout failures inspected; no holdout evaluation during this audit.",
            "live_smoke":"docs/audit/live-smoke/live-smoke.json: two authorized synthetic Gemini attempts, both healthy; source parity documented separately.",
            "release_gate":"awaiting_final_audit_reconciliation", "committed_or_pushed":False,
            "official_results_provenance":"Root results.json measures historical revora-release-rc4 (e682a7d43ada298a39cc158fbda0caa8cb11ac4f720aff853f93e041e0ce6d78). It does not measure this corrected candidate.",
        }
        rc4_copy = ROOT / "docs/verification/rc4-manifest.json"
        rc4_eval = ROOT / "docs/verification/final-evaluation-rc4/evaluated-manifest.json"
        if rc4_eval.exists() and not rc4_copy.exists():
            rc4_copy.write_bytes(rc4_eval.read_bytes())
        MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (ROOT / "experiments/release_candidate_manifest_rc4_1.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"Frozen {manifest['release_candidate']}: {digest} ({len(files)} files)")

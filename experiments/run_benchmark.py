"""Reproducible M2 benchmark runner for Stage A screening & Stage B dev_tune evaluation.

Usage:
  python experiments/run_benchmark.py --split stage_a --mode semantic --provider gemini --model gemini-3.5-flash-lite
  python experiments/run_benchmark.py --split dev_tune --mode e2e --strategy threadsense_v1 --context C_crm_norm

Safety rules:
- Refuses local_holdout unless --allow-holdout-dangerously is passed (never used in M2).
- Never logs or persists API keys.
- Resets mock-tools via /admin/reset before each paired e2e run so initial state is identical.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.config import Settings  # noqa: E402
from agent.context import RequestContext  # noqa: E402
from agent.deterministic.identity import reconcile_identity  # noqa: E402
from agent.deterministic.injection_scanner import scan_messages_for_injection  # noqa: E402
from agent.llm.prompts import get_prompt_spec  # noqa: E402
from agent.main import build_semantic_extractor  # noqa: E402
from agent.models import ThreadInput  # noqa: E402
from agent.pipeline.action_guard import ActionGuardPipeline  # noqa: E402
from agent.pipeline.coordinator import SingleFlightCoordinator  # noqa: E402
from agent.schema_validator import OfficialSchemaValidator  # noqa: E402
from agent.tools.client import MockToolsClient  # noqa: E402
from experiments.error_attribution import attribute_errors  # noqa: E402
from experiments.metrics import score_end_to_end, score_raw_semantic  # noqa: E402


def _load_split_ids(split: str, *, allow_holdout: bool = False) -> list[str]:
    if split == "stage_a":
        m = json.loads((ROOT / "experiments/stage_a_manifest.json").read_text(encoding="utf-8"))
        return [x["thread_id"] for x in m["threads"]]
    splits = json.loads((ROOT / "docs/splits_manifest.json").read_text(encoding="utf-8"))
    if split == "dev_tune":
        return splits["dev_tune"]
    if split == "local_holdout":
        if not allow_holdout:
            raise ValueError("local_holdout is locked! Pass --allow-holdout-dangerously only for the single frozen RC gate.")
        return splits["local_holdout"]
    raise ValueError(f"Unsupported split: {split}")


def _build_fixture_tools_transport() -> httpx.AsyncBaseTransport:
    """Controlled in-memory mock-tools ASGI transport for semantic-only experiments."""
    mock_dir = ROOT / "mock-tools"
    if str(mock_dir) not in sys.path:
        sys.path.insert(0, str(mock_dir))
    import app as mock_appmod  # type: ignore  # noqa: E402

    mock_appmod.cfg.failure_rate = 0.0
    mock_appmod.cfg.min_delay_ms = 0
    mock_appmod.cfg.max_delay_ms = 0
    mock_appmod.load_state()
    return httpx.ASGITransport(app=mock_appmod.app)


async def run_experiment(args: argparse.Namespace) -> dict[str, Any]:
    base_cfg = Settings()
    tids = _load_split_ids(args.split, allow_holdout=args.allow_holdout_dangerously)
    splits = json.loads((ROOT / "docs/splits_manifest.json").read_text(encoding="utf-8"))
    if args.split != "local_holdout":
        assert not (set(tids) & set(splits["local_holdout"])), "Holdout leakage detected!"
    settings = Settings(
        llm_provider=args.provider,
        llm_model=args.model,
        llm_api_key=args.api_key or base_cfg.llm_api_key,
        mock_tools_url=args.tools,
        prompt_strategy=args.strategy,
        context_mode=args.context,
        enable_targeted_verification=not args.no_verify,
        llm_rpm_limit=args.rpm,
        llm_thinking_budget=args.thinking_budget,
    )

    _, _, prompt_ver = get_prompt_spec(settings.prompt_strategy)

    if args.mode == "e2e" and args.reset_tools:
        requests.post(args.tools.rstrip("/") + "/admin/reset", timeout=15).raise_for_status()

    tools_transport = _build_fixture_tools_transport() if args.mode == "semantic" else None
    records: list[dict[str, Any]] = []

    async with httpx.AsyncClient() as llm_http:
        extractor = build_semantic_extractor(settings, llm_http)
        async with httpx.AsyncClient(transport=tools_transport) as tools_http:
            tools_client = MockToolsClient(tools_http, settings)
            pipeline = ActionGuardPipeline(
                settings=settings,
                tools=tools_client,
                extractor=extractor,
                validator=OfficialSchemaValidator(ROOT / "schema"),
                coordinator=SingleFlightCoordinator(),
            )

            for tid in tids:
                thread = json.loads((ROOT / f"dev/labelled/threads/{tid}.json").read_text(encoding="utf-8"))
                label = json.loads((ROOT / f"dev/labelled/labels/{tid}.json").read_text(encoding="utf-8"))
                t0 = time.perf_counter()

                if args.mode == "semantic":
                    ctx = RequestContext(
                        thread_id=tid,
                        dealership=thread["dealership"],
                        deadline_s=settings.request_deadline_s,
                        commit_reserve_s=settings.commit_reserve_s,
                    )
                    th_obj = ThreadInput.model_validate(thread)
                    inj = scan_messages_for_injection(th_obj.messages)
                    ident = await reconcile_identity(ctx, tools_client, th_obj.messages)
                    prop = await extractor.extract(ctx, th_obj, ident, inj)
                    art = None
                else:
                    art = await pipeline.process_thread(thread)
                    prop = art.raw_proposal

                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                records.append(
                    {
                        "thread_id": tid,
                        "thread": thread,
                        "label": label,
                        "expected": label["expected"],
                        "raw_proposal": prop,
                        "artifacts": art,
                        "latency_ms": latency_ms,
                    }
                )

    raw_metrics = score_raw_semantic(records)
    server_tickets = None
    if args.mode == "e2e":
        server_tickets = requests.get(args.tools.rstrip("/") + "/admin/tickets", timeout=15).json()["tickets"]
    e2e_metrics = score_end_to_end(records, server_tickets=server_tickets) if args.mode == "e2e" else None
    attribution = attribute_errors(records) if args.mode == "e2e" else None

    eff = {
        "provider_http_attempts": 0,
        "successful_inference_calls": 0,
        "failed_inference_attempts": 0,
        "verification_calls_triggered": 0,
        "verification_calls_completed": 0,
        "retry_scheduled_count": 0,
        "quota_breaker_short_circuits": 0,
        "unknown_usage_threads": 0,
        "total_prompt_tokens": 0,
        "total_completion_tokens": 0,
        "total_reasoning_tokens": 0,
        "threads_with_reasoning_tokens": 0,
    }
    for r in records:
        art = r.get("artifacts")
        prop = r.get("raw_proposal")
        if prop is not None:
            eff["total_prompt_tokens"] += prop.prompt_tokens
            eff["total_completion_tokens"] += prop.completion_tokens
            if prop.reasoning_tokens is not None:
                eff["total_reasoning_tokens"] += prop.reasoning_tokens
                eff["threads_with_reasoning_tokens"] += 1
            if not prop.usage_available:
                eff["unknown_usage_threads"] += 1
        if art is not None:
            for ev in art.events:
                if ev.event_type == "provider_http_attempt_started":
                    eff["provider_http_attempts"] += 1
                elif ev.event_type == "llm_call_completed":
                    eff["successful_inference_calls"] += 1
                    if ev.stage == "semantic_verification":
                        eff["verification_calls_completed"] += 1
                elif ev.event_type == "llm_call_failed":
                    eff["failed_inference_attempts"] += 1
                elif ev.event_type == "targeted_verification_triggered":
                    eff["verification_calls_triggered"] += 1
                elif ev.event_type == "llm_retry_scheduled":
                    eff["retry_scheduled_count"] += 1
                elif ev.event_type == "quota_circuit_breaker_open":
                    eff["quota_breaker_short_circuits"] += 1

    result_bundle = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "prompt_version": prompt_ver,
        "context_mode": settings.context_mode,
        "targeted_verification": settings.enable_targeted_verification,
        "split": args.split,
        "mode": args.mode,
        "raw_semantic_metrics": raw_metrics,
        "e2e_metrics": e2e_metrics,
        "efficiency_summary": eff,
        "error_attribution": attribution,
        "per_thread": [
            {
                "thread_id": r["thread_id"],
                "latency_ms": r["latency_ms"],
                "raw_proposal": r["raw_proposal"].model_dump(mode="json") if r["raw_proposal"] else None,
                "ticket_output": r["artifacts"].ticket.model_dump(mode="json") if r["artifacts"] else None,
            }
            for r in records
        ],
    }
    return result_bundle


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["stage_a", "dev_tune", "local_holdout"], default="stage_a")
    ap.add_argument("--allow-holdout-dangerously", action="store_true")
    ap.add_argument("--mode", choices=["semantic", "e2e"], default="semantic")
    ap.add_argument("--provider", default="gemini")
    ap.add_argument("--model", default="gemini-3.5-flash-lite")
    ap.add_argument("--api-key", default=None)
    ap.add_argument("--tools", default="http://localhost:8081")
    ap.add_argument(
        "--strategy",
        choices=["direct_v1", "threadsense_v1", "direct_v2_compact", "threadsense_v2_compact", "direct_v3_compact", "direct_v4_compact", "direct_v5_compact", "direct_v6_compact"],
        default="direct_v4_compact",
    )
    ap.add_argument("--context", choices=["A_conv_only", "B_crm", "C_crm_norm"], default="C_crm_norm")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--rpm", type=int, default=0)
    ap.add_argument("--thinking-budget", type=int, default=0)
    ap.add_argument("--reset-tools", action="store_true", default=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    bundle = asyncio.run(run_experiment(args))
    out_dir = ROOT / "experiments/results"
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = args.out or f"{args.split}_{args.mode}_{args.provider}_{args.strategy}_{args.context}.json"
    out_path = out_dir / fname.replace("/", "_")
    out_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved benchmark artifact -> {out_path}")
    print(json.dumps({"raw": bundle["raw_semantic_metrics"], "e2e": bundle["e2e_metrics"]}, indent=2))


if __name__ == "__main__":
    main()

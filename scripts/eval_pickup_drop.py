"""Section 3 A/B benchmark: pickup_drop vs service_booking discrimination across 12 independent synthetic cases + permitted dev examples."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MOCK_DIR = ROOT / "mock-tools"
if str(MOCK_DIR) not in sys.path:
    sys.path.insert(0, str(MOCK_DIR))
import app as mock_appmod  # type: ignore  # noqa: E402

from agent.config import Settings  # noqa: E402
from agent.context import RequestContext  # noqa: E402
from agent.deterministic.identity import reconcile_identity  # noqa: E402
from agent.deterministic.injection_scanner import scan_messages_for_injection  # noqa: E402
from agent.main import build_semantic_extractor  # noqa: E402
from agent.models import ThreadInput  # noqa: E402
from agent.pipeline.action_guard import ActionGuardPipeline  # noqa: E402
from agent.pipeline.coordinator import SingleFlightCoordinator  # noqa: E402
from agent.schema_validator import OfficialSchemaValidator  # noqa: E402
from agent.tools.client import MockToolsClient  # noqa: E402
from agent.llm.budget import PublicInferenceBudget, public_budget_scope
from agent.llm.prompts import get_prompt_spec

ARTIFACT = ROOT / "docs/verification/pickup-comparison.json"
LEDGER = ROOT / "data/final_release/inference_attempts.db"

SYNTHETIC_CASES: list[dict[str, Any]] = [
    {
        "id": "PD_01_EXPLICIT_PICKUP",
        "expected_intent": "pickup_drop",
        "expected_pickup": True,
        "msgs": [("customer", "Need driver pickup tomorrow morning at 9am from Indiranagar for my Baleno.")],
    },
    {
        "id": "PD_02_EXPLICIT_DROP",
        "expected_intent": "pickup_drop",
        "expected_pickup": True,
        "msgs": [("customer", "Service ho gaya ho toh car ghar drop karwa dena aaj shaam ko.")],
    },
    {
        "id": "PD_03_PICKUP_PLUS_PERIODIC",
        "expected_intent": "pickup_drop",
        "expected_pickup": True,
        "msgs": [("customer", "सुबह घर से गाड़ी पिकअप करवा दो सोमवार को, 20k की रेगुलर सर्विसिंग के लिए।")],
    },
    {
        "id": "PD_04_PICKUP_PLUS_FAULT",
        "expected_intent": "pickup_drop",
        "expected_pickup": True,
        "msgs": [("customer", "AC cooling bilkul low ho gayi hai, kal subah ghar se pickup bhej do check karne.")],
    },
    {
        "id": "PD_05_PICKUP_NEGOTIATION",
        "expected_intent": "pickup_drop",
        "expected_pickup": True,
        "msgs": [
            ("customer", "Saturday morning pickup milega?"),
            ("dealer", "Saturday full hai, Monday afternoon pickup available hai."),
            ("customer", "Theek hai Monday afternoon pickup book kar do."),
        ],
    },
    {
        "id": "PD_06_CHARGES_INQUIRY",
        "expected_intent": "payment_query",
        "expected_pickup": False,
        "msgs": [("customer", "Do you charge extra for home pickup and drop, or is pickup free with periodic service?")],
    },
    {
        "id": "PD_07_SELF_DELIVERY",
        "expected_intent": "service_booking",
        "expected_pickup": False,
        "msgs": [("customer", "Main khud workshop aa jaunga Saturday subah periodic service ke liye, no pickup needed.")],
    },
    {
        "id": "PD_08_DEALER_ONLY_OFFER",
        "expected_intent": "service_booking",
        "expected_pickup": False,
        "msgs": [
            ("customer", "Creta service karwani hai next week."),
            ("dealer", "Sir Monday morning home pickup arrange karein kya?"),
            ("customer", "Office timing check karke batata hu abhi confirm mat karo."),
        ],
    },
    {
        "id": "PD_09_REJECTED_PICKUP_SELF",
        "expected_intent": "service_booking",
        "expected_pickup": False,
        "msgs": [
            ("dealer", "Ma'am driver pickup bhejein kal subah?"),
            ("customer", "Nahi pickup mat bhejo, main khud 2027-01-16 afternoon ko car workshop drop kar dungi."),
        ],
    },
    {
        "id": "PD_10_WITHDRAWN_PICKUP",
        "expected_intent": "cancel",
        "expected_pickup": False,
        "msgs": [
            ("customer", "2027-01-16 morning pickup book karo please."),
            ("customer", "Wait cancel pickup, trip postponed so don't send driver."),
        ],
    },
    {
        "id": "PD_11_HISTORICAL_PICKUP",
        "expected_intent": "payment_query",
        "expected_pickup": False,
        "msgs": [("customer", "Last month your pickup driver charged Rs 400 extra. Check invoice #442 and share final pending amount?")],
    },
    {
        "id": "PD_12_SAFETY_EMERGENCY_PICKUP",
        "expected_intent": "pickup_drop",
        "expected_pickup": True,
        "msgs": [("customer", "Brakes bilkul fail ho rahe hain chalte waqt aur bonnet se dhuan aa raha hai! Please tow/pickup bhejo urgent!")],
    },
    {"id":"PD_13_INCIDENTAL_COMPLAINT", "expected_intent":"complaint", "expected_pickup":False,
     "msgs":[("customer", "आपका ड्राइवर पिछली बार पिकअप करके गया था। अब ब्रेक फेल हो रहे हैं, गाड़ी चलाना खतरनाक है। तुरंत मैनेजर से बात करवाइए।")]},
]


def _build_thread(cid: str, msgs: list[tuple[str, str]]) -> dict[str, Any]:
    phone = mock_appmod.CUSTOMERS[0]["phones"][0]
    return {
        "thread_id": cid,
        "dealership": "Sharma Motors Service, Bengaluru",
        "now": "2027-01-14T10:00:00+05:30",
        "messages": [
            {
                "id": f"m{i+1}",
                "channel": "whatsapp",
                "sender": s,
                "phone": phone if s == "customer" else "+918040001234",
                "ts": f"2027-01-14T10:0{i}:00+05:30",
                "type": "text",
                "text": txt,
            }
            for i, (s, txt) in enumerate(msgs)
        ],
    }


async def eval_strategy(strategy: str, *, dev_ids: list[str], rpm: int) -> dict[str, Any]:
    mock_appmod.cfg.failure_rate = 0.0
    mock_appmod.cfg.min_delay_ms = 0
    mock_appmod.cfg.max_delay_ms = 0
    mock_appmod.load_state()
    base = Settings()
    cfg = Settings(
        mock_tools_url="http://mock-tools.local",
        schema_dir=ROOT / "schema",
        llm_provider="gemini",
        llm_model="gemini-3.5-flash-lite",
        llm_api_key=base.llm_api_key,
        prompt_strategy=strategy,  # type: ignore[arg-type]
        context_mode="A_conv_only",
        enable_targeted_verification=True,
        llm_rpm_limit=rpm,
    )
    results = []
    async with httpx.AsyncClient() as llm_http, httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_appmod.app)) as tools_http:
        extractor = build_semantic_extractor(cfg, llm_http)
        pipe = ActionGuardPipeline(
            settings=cfg,
            tools=MockToolsClient(tools_http, cfg),
            extractor=extractor,
            validator=OfficialSchemaValidator(ROOT / "schema"),
            coordinator=SingleFlightCoordinator(),
        )
        for case in SYNTHETIC_CASES:
            th = _build_thread(case["id"], case["msgs"])
            art = await pipe.process_thread(th)
            if art.safe_mode_reason:
                raise RuntimeError("Healthy comparison stopped: " + art.safe_mode_reason.split(":", 1)[0])
            pred = art.ticket.intent
            results.append({
                "id": case["id"],
                "expected_intent": case["expected_intent"],
                "expected_pickup": case["expected_pickup"],
                "pred_intent": pred,
                "raw_intent": art.raw_proposal.intent if art.raw_proposal else None,
                "pickup_correct": (pred == "pickup_drop") == case["expected_pickup"],
                "exact_intent_match": pred == case["expected_intent"],
                "escalate": art.ticket.escalation.escalate,
                "usage": art.ticket.usage.model_dump(),
                "provider_attempts": sum(e.event_type == "provider_http_attempt_started" for e in art.events),
                "failed_attempts": sum(e.event_type == "llm_call_failed" for e in art.events),
            })
            ARTIFACT.with_suffix(".jsonl").open("a", encoding="utf-8").write(json.dumps({"strategy":strategy,**results[-1]}, ensure_ascii=False)+"\n")
            print(f"{strategy}: {case['id']} => {pred}", flush=True)
        for tid in dev_ids:
            th = json.loads((ROOT / f"dev/labelled/threads/{tid}.json").read_text(encoding="utf-8"))
            lab = json.loads((ROOT / f"dev/labelled/labels/{tid}.json").read_text(encoding="utf-8"))["expected"]
            art = await pipe.process_thread(th)
            if art.safe_mode_reason:
                raise RuntimeError("Healthy comparison stopped: " + art.safe_mode_reason.split(":", 1)[0])
            pred = art.ticket.intent
            results.append({
                "id": tid,
                "expected_intent": lab["intent"],
                "expected_pickup": lab["intent"] == "pickup_drop",
                "pred_intent": pred,
                "raw_intent": art.raw_proposal.intent if art.raw_proposal else None,
                "pickup_correct": (pred == "pickup_drop") == (lab["intent"] == "pickup_drop"),
                "exact_intent_match": pred == lab["intent"],
                "escalate": art.ticket.escalation.escalate,
                "ticket": art.ticket.model_dump(mode="json"),
                "usage": art.ticket.usage.model_dump(),
                "provider_attempts": sum(e.event_type == "provider_http_attempt_started" for e in art.events),
            })
            ARTIFACT.with_suffix(".jsonl").open("a", encoding="utf-8").write(json.dumps({"strategy":strategy,**results[-1]}, ensure_ascii=False)+"\n")
            print(f"{strategy}: {tid} => {pred}", flush=True)

    tp = sum(1 for r in results if r["expected_pickup"] and r["pred_intent"] == "pickup_drop")
    fp = sum(1 for r in results if not r["expected_pickup"] and r["pred_intent"] == "pickup_drop")
    fn = sum(1 for r in results if r["expected_pickup"] and r["pred_intent"] != "pickup_drop")
    f1 = (2 * tp / (2 * tp + fp + fn)) if (2 * tp + fp + fn) else 0.0
    return {
        "strategy": strategy,
        "prompt_hash": get_prompt_spec(strategy)[2],
        "n_cases": len(results),
        "pickup_f1": round(f1, 4),
        "pickup_tp": tp,
        "pickup_fp": fp,
        "pickup_fn": fn,
        "binary_pickup_acc": round(sum(1 for r in results if r["pickup_correct"]) / len(results), 4),
        "exact_intent_acc": round(sum(1 for r in results if r["exact_intent_match"]) / len(results), 4),
        "cases": results,
    }


async def main_async(rpm: int) -> dict[str, Any]:
    # Compare v4 baseline vs v5 across 12 synthetic + 4 permitted DEV_TUNE cases (D040, D055, D001, D018)
    dev_sample = ["D040", "D055", "D001", "D018"]
    splits = json.loads((ROOT / "docs/splits_manifest.json").read_text(encoding="utf-8"))
    assert not (set(dev_sample) & set(splits["local_holdout"])), "Holdout leak blocked!"
    v4 = await eval_strategy("direct_v4_compact", dev_ids=dev_sample, rpm=rpm)
    v5 = await eval_strategy("direct_v5_compact", dev_ids=dev_sample, rpm=rpm)
    return {"baseline_v4": v4, "candidate_v5": v5}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpm", type=int, default=12)
    args = ap.parse_args()
    if ARTIFACT.exists() or ARTIFACT.with_suffix(".jsonl").exists():
        raise SystemExit("Comparison artifacts already exist; preserve them and choose a new run explicitly.")
    with public_budget_scope(PublicInferenceBudget(LEDGER, 160)):
        out = asyncio.run(main_async(args.rpm))
    ARTIFACT.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        k: {m: v[m] for m in ("strategy", "n_cases", "pickup_f1", "pickup_tp", "pickup_fp", "pickup_fn", "binary_pickup_acc", "exact_intent_acc")}
        for k, v in out.items()
    }, indent=2))

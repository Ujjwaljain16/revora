"""Small synthetic comparison of extraction uncertainty vs ordinary staff workflow."""
import asyncio
import json
from pathlib import Path
import httpx
from scripts.eval_pickup_drop import _build_thread, ROOT, LEDGER
from agent.config import Settings
from agent.context import RequestContext
from agent.main import build_semantic_extractor
from agent.models import ThreadInput, IdentityReconciliation, IdentityState
from agent.deterministic.injection_scanner import scan_messages_for_injection
from agent.llm.budget import PublicInferenceBudget, public_budget_scope

CASES = [
    ("service", "Please book my car service on 2027-01-16 afternoon.", False),
    ("billing", "Please send the invoice for yesterday's oil change.", False),
    ("status", "When will the repairs be finished? Please send a progress update.", False),
    ("insurance", "Please arrange renewal of my car insurance policy.", False),
    ("escalation", "I am furious that your workshop scratched my door. Call the manager now!", False),
    ("ambiguity", "Maybe Tuesday or Friday, morning or evening, I haven't decided when to bring the car.", True),
]

async def main():
    result = {}
    for strategy in ["direct_v5_compact","direct_v6_compact"]:
        cfg = Settings(prompt_strategy=strategy,llm_rpm_limit=6,llm_max_retries=0)
        rows = []
        async with httpx.AsyncClient() as client:
            ext = build_semantic_extractor(cfg,client)
            for name,text,expected in CASES:
                th=ThreadInput.model_validate(_build_thread("REVIEW_"+name,[("customer",text)]))
                prop=await ext.extract(RequestContext(thread_id=th.thread_id,dealership=th.dealership),th,
                    IdentityReconciliation(state=IdentityState.UNKNOWN_CUSTOMER),scan_messages_for_injection(th.messages))
                if prop.inference_error: raise RuntimeError(prop.inference_error.split(":",1)[0])
                rows.append({"case":name,"expected_review":expected,"actual_review":prop.needs_human,
                    "intent":prop.intent,"escalate":prop.escalation_angry or prop.escalation_safety_risk or prop.escalation_legal_threat,
                    "usage":{"calls":prop.llm_calls,"prompt_tokens":prop.prompt_tokens,"completion_tokens":prop.completion_tokens}})
                print(strategy,name,prop.needs_human,flush=True)
        result[strategy]={"correct":sum(r['expected_review']==r['actual_review'] for r in rows),"n":len(rows),"cases":rows}
    return result

if __name__ == "__main__":
    with public_budget_scope(PublicInferenceBudget(LEDGER,160)):
        result=asyncio.run(main())
    (ROOT/"docs/verification/review-semantics.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(json.dumps(result,indent=2))

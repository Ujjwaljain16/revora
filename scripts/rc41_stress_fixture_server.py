"""OFFLINE RC4.1 stress-test fixture server: controlled provider, real HTTP mock-tools."""
from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import uvicorn

from agent.config import Settings
from agent.llm.budget import PublicInferenceBudget, public_budget_scope
from agent.main import create_app


class RC41StressTransport(httpx.AsyncBaseTransport):
    def __init__(self, directory: Path) -> None:
        self.network = httpx.AsyncHTTPTransport(retries=0)
        self.directory = Path(directory)
        self.retried_threads: set[str] = set()
        self.post_commit_fault_done = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "rc41-offline-provider.invalid":
            raw = request.content.decode("utf-8", errors="replace")
            status = 200
            if "stress-provider-retry" in raw and "stress-provider-retry" not in self.retried_threads:
                self.retried_threads.add("stress-provider-retry")
                status = 503
            elif "stress-daily-quota" in raw:
                status = 429

            if status != 200:
                msg = "Daily quota exceeded: requests per day" if status == 429 else "temporary provider unavailable"
                return httpx.Response(status, json={"error": {"message": msg}})

            # Targeted verification pass or malformed primary handling
            if "Verify the following extraction" in raw:
                v_obj = {
                    "intent": "cancel",
                    "escalation_legal_threat": False,
                    "escalation_safety_risk": False,
                    "escalation_angry": False,
                    "escalation_quote": None,
                    "sales_is_lead": False,
                    "sales_interest": "none",
                    "sales_quote": None,
                    "sales_msg_id": None,
                    "slot_date_iso": None,
                    "slot_window": None,
                    "slot_is_ambiguous": False,
                    "needs_human": False,
                }
                return httpx.Response(
                    200,
                    json={
                        "candidates": [{"content": {"parts": [{"text": json.dumps(v_obj)}]}}],
                        "usageMetadata": {"promptTokenCount": 42, "candidatesTokenCount": 14},
                    },
                )

            proposal: dict = {"intent": "other", "issue_category": "none", "mood": "neutral"}
            if "stress-book-" in raw:
                proposal.update(
                    intent="service_booking",
                    issue_category="periodic_service",
                    slot_date_iso="2027-01-16",
                    slot_window="afternoon",
                )
            elif "stress-noslot-" in raw:
                proposal.update(
                    intent="service_booking",
                    issue_category="periodic_service",
                    slot_date_iso="2027-01-18",
                    slot_window="morning",
                )
            elif "stress-escalate-safety" in raw:
                proposal.update(
                    intent="complaint",
                    issue_category="brakes",
                    mood="frustrated",
                    escalation_safety_risk=True,
                    escalation_quote="brakes fail ho gaye",
                )
            elif "stress-sales-" in raw:
                proposal.update(
                    intent="other",
                    issue_category="none",
                    sales_is_lead=True,
                    sales_interest="exchange",
                    sales_quote="looking to exchange my old car",
                )
            elif "stress-verify-" in raw:
                # Deliberately triggers cancel_intent_with_future_slot verification pass
                proposal.update(
                    intent="cancel",
                    issue_category="none",
                    slot_date_iso="2027-01-16",
                )
            elif "stress-post-commit" in raw:
                proposal.update(
                    intent="status_query",
                    issue_category="none",
                )
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": json.dumps(proposal)}]}}],
                    "usageMetadata": {"promptTokenCount": 55, "candidatesTokenCount": 18},
                },
            )

        if (
            request.url.path == "/create_ticket"
            and "stress-post-commit" in request.content.decode("utf-8", errors="replace")
            and not self.post_commit_fault_done
        ):
            self.post_commit_fault_done = True
            request.headers["X-Test-Force-Fail"] = "after"
        return await self.network.handle_async_request(request)

    async def aclose(self) -> None:
        await self.network.aclose()


if __name__ == "__main__":
    if os.environ.get("REVORA_OFFLINE_STRESS") != "1":
        raise SystemExit("Controlled offline stress fixture requires REVORA_OFFLINE_STRESS=1.")
    cfg = Settings(
        _env_file=None,
        llm_provider="gemini",
        llm_model="gemini-3.5-flash-lite",
        llm_api_key="offline-stress-key",
        llm_base_url="http://rc41-offline-provider.invalid",
        llm_max_retries=2,
        llm_backoff_base_s=0.01,
        llm_backoff_max_s=0.02,
        llm_rpm_limit=0,
        cockpit_seed_samples=False,
        enable_targeted_verification=True,
        deployment_mode="evaluation",
        public_demo_mode=False,
    )
    directory = Path(cfg.cockpit_db_path).parent
    client = httpx.AsyncClient(transport=RC41StressTransport(directory))
    ledger = PublicInferenceBudget(directory / "stress-attempts.db", 500)
    with public_budget_scope(ledger):
        uvicorn.run(create_app(settings=cfg, http_client=client), host="0.0.0.0", port=8000, log_level="warning")

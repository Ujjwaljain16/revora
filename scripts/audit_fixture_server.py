"""OFFLINE audit entrypoint only: controlled provider, actual HTTP mock tools.

Never selected by production Compose. No failure-control HTTP routes are added.
"""
import json
import os
from pathlib import Path

import httpx
import uvicorn

from agent.config import Settings
from agent.main import create_app
from agent.llm.budget import PublicInferenceBudget, public_budget_scope


class FixtureTransport(httpx.AsyncBaseTransport):
    def __init__(self, directory):
        self.network = httpx.AsyncHTTPTransport(retries=0)
        self.directory = Path(directory)
        self.retried = False
        self.post_commit_fault = False

    async def handle_async_request(self, request):
        if request.url.host == "audit-provider.invalid":
            raw = request.content.decode()
            status = 200
            if "audit-provider-retry" in raw and not self.retried:
                self.retried = True
                status = 503
            if "audit-provider-exhaustion" in raw:
                status = 429
            self.directory.mkdir(parents=True, exist_ok=True)
            with (self.directory / "provider-attempts.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"observed_status": status}) + "\n")
            if status != 200:
                message = "Daily quota exceeded: requests per day" if status == 429 else "temporary provider error"
                return httpx.Response(status, json={"error": {"message": message}})
            proposal = {"intent": "other", "issue_category": "none", "mood": "neutral"}
            if "audit-valid-booking" in raw or "audit-invented-booking" in raw:
                proposal.update(intent="service_booking", issue_category="periodic_service",
                    slot_date_iso="2027-01-16", slot_window="afternoon")
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(proposal)}]}}],
                "usageMetadata": {"promptTokenCount": 37, "candidatesTokenCount": 13}})
        if request.url.path == "/create_ticket" and "audit-valid-booking" in request.content.decode() and not self.post_commit_fault:
            self.post_commit_fault = True
            request.headers["X-Test-Force-Fail"] = "after"
        return await self.network.handle_async_request(request)

    async def aclose(self):
        await self.network.aclose()


if __name__ == "__main__":
    if os.environ.get("REVORA_OFFLINE_AUDIT") != "1":
        raise SystemExit("This controlled fixture requires explicit offline audit mode.")
    cfg = Settings(_env_file=None, llm_provider="gemini", llm_api_key="offline-fixture-key",
        llm_base_url="http://audit-provider.invalid", llm_max_retries=1,
        llm_backoff_base_s=.01, llm_backoff_max_s=.01, llm_rpm_limit=0,
        cockpit_seed_samples=False, enable_targeted_verification=False)
    directory = Path(cfg.cockpit_db_path).parent
    client = httpx.AsyncClient(transport=FixtureTransport(directory))
    ledger = PublicInferenceBudget(directory / "audit-attempts.db", 100)
    with public_budget_scope(ledger):
        uvicorn.run(create_app(settings=cfg, http_client=client), host="0.0.0.0", port=8000, log_level="warning")

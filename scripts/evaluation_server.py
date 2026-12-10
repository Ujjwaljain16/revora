"""Local verification server: ordinary grader-compatible /process with an outer run budget."""
import os
import uvicorn
from agent.main import create_app
from agent.llm.budget import PublicInferenceBudget, public_budget_scope

if __name__ == "__main__":
    ledger = PublicInferenceBudget(os.environ["VERIFICATION_BUDGET_PATH"], int(os.environ.get("VERIFICATION_ATTEMPT_CAP", "160")))
    with public_budget_scope(ledger):
        uvicorn.run(create_app(), host="0.0.0.0", port=8000, log_level="warning")

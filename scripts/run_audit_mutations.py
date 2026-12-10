"""Small destructive-code experiments in isolated copies, never in the working tree."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from scripts.freeze_release import ROOT, fingerprint


MUTATIONS = [
    ("authorization_removed", "agent/pipeline/action_guard.py",
     "if authorization.state != AuthorizationState.AUTHORIZED:", "if False:",
     "tests/test_audit_regressions.py::test_positive_booking_authorization"),
    ("semantic_abstention_removed", "agent/pipeline/action_guard.py",
     "needs_human = proposal.needs_human", "needs_human = False",
     "tests/test_audit_regressions.py::test_semantic_abstention_creates_no_slot_ticket"),
    ("idempotency_key_randomized", "agent/tools/client.py",
     "digest = hashlib.sha256(raw).hexdigest()[:24]", "digest = str(random.random())",
     "tests/test_release_hardening.py::test_replay_matrix_and_capacity"),
    ("pending_commit_conflict_ignored", "agent/tools/client.py",
     "if immutable_payload != proposed_payload:", "if False:",
     "tests/test_independent_audit.py::test_unknown_commit_payload_survives_changed_process_request"),
    ("public_budget_bypassed", "agent/llm/budget.py", "if scope:", "if False:",
     "tests/test_release_hardening.py::test_public_http_concurrent_budget_and_restart_safe_mode"),
    ("wrong_slot_response_accepted", "agent/pipeline/action_guard.py",
     "and slot_res.slot.date == requested_slot.date and slot_res.slot.window == requested_slot.window", "and True",
     "tests/test_independent_audit.py::test_wrong_date_tool_response_cannot_authorize_another_slot"),
    ("advisor_read_ownership_bypassed", "agent/cockpit_store.py",
     '(session_id, thread_id),', '(LIVE_PROCESS_SESSION, thread_id),',
     "tests/test_audit_regressions.py::test_process_is_visible_only_to_advisor"),
]


def execute():
    _, files = fingerprint()
    results = []
    out = ROOT / "docs/audit/mutations"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="revora-mutations-") as temp:
        copy = Path(temp)
        for name in files:
            target = copy / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / name).read_bytes())
        # No .env, private databases or labelled/holdout threads are copied.
        env = os.environ.copy()
        env.update(LLM_PROVIDER="stub", LLM_API_KEY="", PYTHONPATH=str(copy))
        for name, path, original, weakened, test in MUTATIONS:
            source = copy / path
            pristine = source.read_bytes()
            text = pristine.decode("utf-8")
            assert original in text, f"Mutation no longer applies: {name}"
            if name == "advisor_read_ownership_bypassed":
                before, marker, method = text.partition("    def _get_thread(")
                assert marker and original in method
                mutated = before + marker + method.replace(original, weakened, 1)
            else:
                mutated = text.replace(original, weakened, 1)
            source.write_bytes(mutated.encode("utf-8"))
            try:
                result = subprocess.run([sys.executable, "-m", "pytest", test, "-q"],
                    cwd=copy, env=env, capture_output=True, text=True, timeout=120)
                (out / f"{name}.txt").write_text(result.stdout + result.stderr, encoding="utf-8")
                # Collection/import failures do not count as a killed behavioral mutation.
                killed = result.returncode == 1 and " failed" in result.stdout and "ERROR collecting" not in result.stdout
                results.append({"mutation": name, "focused_test": test, "exit_code": result.returncode, "behavioral_failure_detected": killed})
            finally:
                source.write_bytes(pristine)
        tests = list(dict.fromkeys(item[-1] for item in MUTATIONS))
        restored = subprocess.run([sys.executable, "-m", "pytest", *tests, "-q"], cwd=copy,
            env=env, capture_output=True, text=True, timeout=120)
        (out / "restored.txt").write_text(restored.stdout + restored.stderr, encoding="utf-8")
    report = {"scope": "Seven selected backend safeguards; not repository-wide mutation coverage",
              "mutations": results, "restored_tests_exit_code": restored.returncode,
              "working_tree_was_mutated": False, "holdout_inputs_copied": False}
    (out / "results.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    assert all(item["behavioral_failure_detected"] for item in results) and restored.returncode == 0


if __name__ == "__main__":
    execute()

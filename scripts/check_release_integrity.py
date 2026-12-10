"""Redacted secret scan and canonical starter-kit integrity checks; never opens holdout data."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/verification"


def check():
    protected = ["schema", "dev", "eval", "mock-tools", "BRIEF.md", "README.md"]
    diff = subprocess.check_output(["git", "diff", "--name-only", "HEAD", "--", *protected], cwd=ROOT, text=True).splitlines()
    patterns = [re.compile(r"AIza[0-9A-Za-z_-]{35}"), re.compile(r"gh[pousr]_[0-9A-Za-z]{30,}"),
                re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")]
    secrets = []
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                value = value.strip().strip("\"'")
                if re.search(r"API_KEY|AUTH_TOKEN|DEMO_TOKEN", key) and len(value) >= 16:
                    secrets.append(value)
    findings = []
    scanned = 0
    for area in ["agent", "frontend", "scripts", "tests", "docs", "experiments", "ai-logs"]:
        for path in (ROOT / area).rglob("*"):
            if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx", ".js", ".json", ".jsonl", ".md", ".txt", ".yml", ".xml"}:
                continue
            relative = path.relative_to(ROOT)
            if any(p in {"node_modules", "__pycache__"} for p in relative.parts): continue
            if "holdout" in str(relative).lower(): continue
            value = path.read_text(encoding="utf-8-sig", errors="replace")
            scanned += 1
            if any(pattern.search(value) for pattern in patterns) or any(secret in value for secret in secrets):
                findings.append(str(relative))
    for name in ["docker-compose.yml", "docker-compose.public.yml", ".env.example", ".dockerignore", "results.json", "DECISIONS.md"]:
        if not (ROOT/name).exists(): continue
        value = (ROOT / name).read_text(encoding="utf-8")
        if any(pattern.search(value) for pattern in patterns) or any(secret in value for secret in secrets): findings.append(name)
    tune = ROOT / "experiments/results/dev_tune_e2e_gemini_direct_v4_compact_A_conv_only_m3rc2.json"
    artifact = json.loads(tune.read_text(encoding="utf-8"))
    result = {"starter_kit_unchanged":not diff, "changed_protected_paths":diff,
        "secret_scan":{"scanned_files":scanned, "finding_paths":findings, "values_redacted":True},
        "historical_tune_artifact":{"path":str(tune.relative_to(ROOT)), "sha256":hashlib.sha256(tune.read_bytes()).hexdigest(),
            "provider":artifact["provider"], "model":artifact["model"], "prompt_version":artifact["prompt_version"],
            "context_mode":artifact["context_mode"], "targeted_verification":artifact["targeted_verification"],
            "split":artifact["split"], "metrics":artifact["e2e_metrics"]},
        "holdout":"Not opened or executed by this check"}
    (OUT / "integrity-and-secrets.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({"starter_kit_unchanged":not diff, "secret_findings":findings, "scanned_files":scanned}))
    assert not diff and not findings


if __name__ == "__main__": check()

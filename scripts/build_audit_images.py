"""Capture clean-build output without PowerShell treating Docker progress as an error."""
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    result = subprocess.run(["docker","compose","-p","revora-audit","build","--no-cache"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    output = ROOT / "docs/verification"
    (output / "docker-build-final.txt").write_text(result.stdout + result.stderr, encoding="utf-8")
    (output / "docker-build-summary.json").write_text(json.dumps({"clean_build":True,"exit_code":result.returncode}), encoding="utf-8")
    print(f"Clean isolated Docker build exit code: {result.returncode}")
    raise SystemExit(result.returncode)

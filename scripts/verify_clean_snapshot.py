"""Build a fresh release snapshot containing only fingerprinted inputs, with no .env or node_modules."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from scripts.freeze_release import ROOT, fingerprint

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=ROOT / "docs/verification")
    args = parser.parse_args()
    digest, files = fingerprint()
    with tempfile.TemporaryDirectory() as temporary:
        stage = Path(temporary)
        for relative in files:
            target = stage / relative; target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT / relative,target)
        assert not (stage / ".env").exists()
        assert not (stage / "frontend/node_modules").exists()
        env = {k:v for k,v in os.environ.items() if not any(x in k.upper() for x in ["API_KEY","AUTH_TOKEN","DEMO_TOKEN"])}
        result = subprocess.run(["docker","compose","--project-directory",str(stage),"-p","revora-clean-snapshot",
            "-f",str(stage/"docker-compose.yml"),"build","--no-cache"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace")
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    (out/"clean-snapshot-build.txt").write_text(result.stdout+result.stderr,encoding="utf-8")
    summary = {"source_tree_sha256":digest,"fingerprinted_inputs":len(files),"env_file_present":False,
        "local_node_modules_present":False,"exit_code":result.returncode,
        "scope":"Fresh working-tree release snapshot. A literal Git clone cannot include uncommitted files until the user approves a commit."}
    (out/"clean-snapshot.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps(summary))
    raise SystemExit(result.returncode)

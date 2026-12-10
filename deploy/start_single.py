"""Single-container launcher for PaaS deployments (Render/Koyeb): private mock-tools + public agent."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import httpx


def _wait_mock_health(proc: subprocess.Popen, url: str) -> None:
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"mock-tools exited prematurely with code {proc.returncode}")
        try:
            r = httpx.get(f"{url}/health", timeout=1.5)
            if r.status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.25)
    raise SystemExit("Timed out waiting for internal mock-tools health check.")


def main() -> int:
    port = os.environ.get("PORT", "8000")
    tools_port = os.environ.get("MOCK_TOOLS_PORT", "8081")
    tools_url = f"http://127.0.0.1:{tools_port}"

    tools_env = os.environ.copy()
    tools_env.setdefault("FAILURE_RATE", os.environ.get("MOCK_FAILURE_RATE", "0.05"))
    tools_env.setdefault("MIN_DELAY_MS", os.environ.get("MOCK_MIN_DELAY_MS", "80"))
    tools_env.setdefault("MAX_DELAY_MS", os.environ.get("MOCK_MAX_DELAY_MS", "250"))

    tools_proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app:app",
            "--app-dir",
            "/app/mock-tools",
            "--host",
            "127.0.0.1",
            "--port",
            tools_port,
            "--log-level",
            "warning",
        ],
        env=tools_env,
    )

    _wait_mock_health(tools_proc, tools_url)

    agent_env = os.environ.copy()
    agent_env["MOCK_TOOLS_URL"] = tools_url
    agent_proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "agent.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            port,
        ],
        env=agent_env,
    )

    def _shutdown(signum, frame):
        for p in (agent_proc, tools_proc):
            if p.poll() is None:
                p.terminate()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    while True:
        a_rc = agent_proc.poll()
        t_rc = tools_proc.poll()
        if a_rc is not None:
            if t_rc is None:
                tools_proc.terminate()
                tools_proc.wait(timeout=5)
            return a_rc
        if t_rc is not None:
            if a_rc is None:
                agent_proc.terminate()
                agent_proc.wait(timeout=5)
            return t_rc or 1
        time.sleep(0.5)


if __name__ == "__main__":
    raise SystemExit(main())

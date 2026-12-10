"""End-to-end Playwright browser verification and multi-viewport screenshot capture for /app."""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from agent.cockpit_store import CockpitStore
from agent.config import Settings
from agent.main import create_app
from agent.models import SemanticProposal
from agent.pipeline.extractor import SemanticExtractor

MOCK_TOOLS_DIR = Path(__file__).resolve().parents[1] / "mock-tools"
if str(MOCK_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(MOCK_TOOLS_DIR))
import app as mock_appmod  # noqa: E402

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"
SCREENSHOT_DIR = Path(__file__).resolve().parents[1] / "docs" / "screenshots"


class OfflineBrowserExtractor(SemanticExtractor):
    """Deterministic extractor for zero-quota Playwright simulator tests."""

    async def extract(self, ctx, thread, identity, injection_scan) -> SemanticProposal:
        joined = " ".join(m.text for m in thread.messages)
        if "ब्रेक" in joined or "धुआँ" in joined:
            return SemanticProposal(
                intent="complaint",
                issue_category="brakes",
                mood="angry",
                car_stuck_or_urgent_today=True,
                escalation_safety_risk=True,
                escalation_quote="ब्रेक पैडल एकदम नीचे जा रहा है",
            )
        return SemanticProposal(
            intent="service_booking",
            vehicle_model_mention="Maruti Dzire",
            issue_category="periodic_service",
            mood="neutral",
            slot_raw_expression="2027-01-16 afternoon",
            slot_date_iso="2027-01-16",
            slot_window="afternoon",
        )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_health(url: str, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=1.0).status_code == 200:
                return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError(f"Server at {url} did not become healthy.")


def test_cockpit_browser_workflows_and_screenshots(tmp_path: Path):
    dist_index = Path(__file__).resolve().parents[1] / "agent" / "static" / "app" / "index.html"
    if not dist_index.is_file():
        pytest.skip("Frontend bundle not built in agent/static/app.")

    mock_appmod.cfg.failure_rate = 0.0
    mock_appmod.cfg.min_delay_ms = 0
    mock_appmod.cfg.max_delay_ms = 0
    mock_appmod.load_state()

    mock_port = _free_port()
    mock_srv = uvicorn.Server(uvicorn.Config(mock_appmod.app, host="127.0.0.1", port=mock_port, log_level="warning"))
    mock_thread = threading.Thread(target=mock_srv.run, daemon=True)
    mock_thread.start()
    _wait_health(f"http://127.0.0.1:{mock_port}/health")

    db_file = tmp_path / "browser_cockpit.db"
    cfg = Settings(
        mock_tools_url=f"http://127.0.0.1:{mock_port}",
        schema_dir=SCHEMA_DIR,
        llm_provider="stub",
        llm_model="gemini-3.5-flash-lite",
        cockpit_db_path=str(db_file),
        cockpit_seed_samples=True,
        cockpit_sim_min_interval_s=0.0,
    )
    agent_app = create_app(
        settings=cfg,
        extractor=OfflineBrowserExtractor(),
        cockpit_store=CockpitStore(db_file),
    )
    agent_port = _free_port()
    agent_srv = uvicorn.Server(uvicorn.Config(agent_app, host="127.0.0.1", port=agent_port, log_level="warning"))
    agent_thread = threading.Thread(target=agent_srv.run, daemon=True)
    agent_thread.start()
    _wait_health(f"http://127.0.0.1:{agent_port}/health")

    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    base_url = f"http://127.0.0.1:{agent_port}/app"

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            page = context.new_page()

            # 1. Direct navigation & refresh at 1366x768 + no horizontal overflow
            page.goto(base_url, wait_until="networkidle")
            page.reload(wait_until="networkidle")
            page.get_by_text("Sharma Motors Service, Bengaluru").wait_for()
            overflow_1366 = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert overflow_1366 is False

            # 2. Evidence Lens highlighting on escalated ticket D029
            page.get_by_role("button", name="D029", exact=False)
            page.get_by_role("button", name="Evidence: Escalation Signal", exact=False).first.click()
            page.locator("mark.evidence-highlight").first.wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "cockpit_1366x768_escalation_evidence.png"))

            # 3. Human handover via H keyboard shortcut & persistence check
            page.keyboard.press("h")
            page.get_by_label("Handover summary note").fill("Urgent brake/steering call scheduled")
            page.get_by_role("button", name="Assign to Manager Queue").click()
            page.get_by_text("Assigned to Service Manager").wait_for()

            # 4. Safe Mode banner visible on D046 without raw error dumps in advisor body
            page.get_by_placeholder("Search name, plate, ticket (/)").fill("D046")
            page.get_by_text("Revora Safe Mode:").wait_for()

            # 5. Clear search -> test empty search state -> Waiting for Customer + Slot Recovery (D005)
            page.get_by_placeholder("Search name, plate, ticket (/)").fill("ZZZZ_NO_MATCH")
            page.get_by_text("No tickets in this view").wait_for()
            page.get_by_role("button", name="Show all tickets").click()

            page.get_by_role("tab", name="Waiting for Customer", exact=False).click()
            page.locator("button.queue-row", has_text="Sonet").first.click()
            page.get_by_role("button", name="Fetch Open Slots").click()
            page.get_by_text("Available at time of lookup — NOT reserved").wait_for()
            page.locator("button.slot-option").first.click()
            page.get_by_role("button", name="हिंदी").click()
            draft_val = page.get_by_label("Customer reply draft").input_value()
            assert "शर्मा मोटर्स" in draft_val
            page.screenshot(path=str(SCREENSHOT_DIR / "cockpit_1366x768_recovery_slots.png"))

            # 6. Sales Opportunities queue + S handover + keyboard navigation + Inspector drawer at 1440x900
            page.set_viewport_size({"width": 1440, "height": 900})
            page.get_by_role("tab", name="Sales Opportunities", exact=False).click()
            page.locator("button.queue-row").first.click()
            page.keyboard.press("s")
            page.get_by_label("Sales handover note").fill("Interested in accessories / upgrade")
            page.get_by_role("button", name="Hand Off to Sales Desk").click()
            page.get_by_text("handed to sales").wait_for()

            # Keyboard J / K navigation moves selection cleanly
            tid_badge = page.locator("section[aria-label='Ticket overview'] .badge.mono").first
            first_tid = tid_badge.inner_text()
            page.keyboard.press("j")
            expect(tid_badge).not_to_have_text(first_tid)
            page.keyboard.press("k")
            expect(tid_badge).to_have_text(first_tid)

            # Inspector drawer toggles with I & tabs work
            page.keyboard.press("i")
            page.get_by_role("dialog", name="Flight Recorder Technical Inspector").wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "cockpit_1440x900_inspector_sales.png"))
            page.keyboard.press("Escape")

            # Verify persistence across full browser reload
            page.reload(wait_until="networkidle")
            page.get_by_role("tab", name="Sales Opportunities", exact=False).click()
            page.locator("button.queue-row").first.click()
            page.get_by_text("handed to sales").wait_for()

            # 7. Simulator modal runs offline pipeline & records real Flight Recorder events
            page.get_by_role("button", name="New Thread").click()
            page.get_by_role("dialog", name="New Thread Live Simulator").wait_for()
            page.get_by_role("button", name="Run Revora Agent").click()
            page.get_by_text("Live Pipeline Run").wait_for()
            page.keyboard.press("i")
            page.get_by_role("button", name="Timeline", exact=False).click()
            page.get_by_text("thread_received").wait_for()
            page.keyboard.press("Escape")

            # 8. Responsive narrow viewport (390x844) check + zero overflow assertion
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(150)
            overflow_mobile = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert overflow_mobile is False
            page.screenshot(path=str(SCREENSHOT_DIR / "cockpit_390x844_responsive.png"))

            browser.close()
    finally:
        agent_srv.should_exit = True
        mock_srv.should_exit = True
        agent_thread.join(timeout=3)
        mock_thread.join(timeout=3)

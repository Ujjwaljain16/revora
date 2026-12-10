"""End-to-end Playwright verification and multi-viewport screenshot capture for / (Landing Page)."""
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


class OfflineLandingExtractor(SemanticExtractor):
    """Deterministic zero-quota extractor for browser landing-page live demo verification."""

    def __init__(self) -> None:
        self.calls = 0

    async def extract(self, ctx, thread, identity, injection_scan) -> SemanticProposal:
        self.calls += 1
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


def test_landing_page_workflows_isolation_and_screenshots(tmp_path: Path):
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

    db_file = tmp_path / "landing_browser.db"
    extractor = OfflineLandingExtractor()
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
        extractor=extractor,
        cockpit_store=CockpitStore(db_file),
    )
    agent_port = _free_port()
    agent_srv = uvicorn.Server(uvicorn.Config(agent_app, host="127.0.0.1", port=agent_port, log_level="warning"))
    agent_thread = threading.Thread(target=agent_srv.run, daemon=True)
    agent_thread.start()
    _wait_health(f"http://127.0.0.1:{agent_port}/health")

    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    base_url = f"http://127.0.0.1:{agent_port}"

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            console_errors: list[str] = []
            page_errors: list[str] = []
            bad_responses: list[str] = []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "response",
                lambda r: bad_responses.append(f"{r.status} {r.url}") if r.status >= 400 else None,
            )

            # 1. Load / cleanly at 1440x900
            page.goto(base_url, wait_until="networkidle")
            expect(page.get_by_role("heading", name="Your next car sale is hiding in a service message.")).to_be_visible()
            assert extractor.calls == 0

            # Capture desktop above-the-fold hero screenshot
            expect(page.get_by_text("Urgent Handovers", exact=True)).to_be_visible()
            expect(page.get_by_text("Zero-Missed Handovers", exact=True)).to_have_count(0)
            page.screenshot(path=str(SCREENSHOT_DIR / "landing_desktop_hero.png"))

            # Verify no horizontal overflow on 1440x900
            overflow_1440 = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert overflow_1440 <= 2, f"Unexpected 1440px horizontal overflow: {overflow_1440}"

            # 2. Interactive Evidence Lens (Section B)
            page.get_by_role("tab", name="Safety Risk Signal").click()
            expect(page.locator("#signal-lens mark.demo-hl-span")).to_contain_text("brake dabane pe")
            page.get_by_role("tab", name="Hidden Opportunity").click()
            expect(page.locator("#signal-lens mark.demo-hl-span")).to_contain_text("Grand Vitara")

            # 3. India Languages Tabs (Section C)
            page.get_by_role("tab", name="Voice-Note Transcripts").click()
            expect(page.locator("#languages")).to_contain_text("does not transcribe raw audio")

            # 4. Real Service Desk Screenshot Showcase (Section D)
            desk_img = page.locator("#service-desk img")
            expect(desk_img).to_be_visible()
            page.get_by_role("tab", name="Slot Recovery & Evidence").click()
            expect(desk_img).to_have_attribute("src", "/screenshots/cockpit_recovery.png")
            page.wait_for_function(
                "() => { const i = document.querySelector('#service-desk img'); return Boolean(i && i.complete && i.naturalWidth > 0); }"
            )

            # 5. Reliability Section (Section E)
            page.get_by_role("tab", name="Definitive 409 Slot-Full Recovery").click()
            expect(page.locator("#reliability")).to_contain_text("HTTP 409 slot_full")

            # 6. Test Revora Live (Section G) - Saved Demos make 0 LLM calls & are clearly badged
            expect(page.get_by_test_id("demo-mode-badge")).to_contain_text("Saved Demonstration")
            page.get_by_role("button", name="2. Hindi Voice-Note Safety Escalation").click()
            expect(page.get_by_test_id("demo-mode-badge")).to_contain_text("D029")
            expect(page.locator("#live-demo")).to_contain_text("Vehicle Safety Risk")
            assert extractor.calls == 0

            # Switch to Live Pipeline, verify saved badge clears, run live pipeline cleanly
            page.get_by_role("tab", name="Run Live Pipeline").click()
            expect(page.get_by_text("Use mock details only. Do not enter real personal or financial information. Live runs share workshop capacity.", exact=True)).to_be_visible()
            expect(page.get_by_test_id("demo-mode-badge")).to_contain_text("Ready for Live Run")
            page.get_by_role("button", name="Run Live Pipeline").click()
            expect(page.get_by_test_id("demo-mode-badge")).to_contain_text("Live Pipeline Output")
            assert extractor.calls == 1

            # Capture Live Demo screenshot at laptop 1366x768
            page.set_viewport_size({"width": 1366, "height": 768})
            page.locator("#live-demo").scroll_into_view_if_needed()
            page.wait_for_timeout(150)
            page.screenshot(path=str(SCREENSHOT_DIR / "landing_live_demo.png"))

            # Scroll back to top for 1366x768 laptop above-the-fold screenshot & overflow check
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(150)
            page.screenshot(path=str(SCREENSHOT_DIR / "landing_laptop_1366.png"))
            overflow_1366 = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert overflow_1366 <= 2, f"Unexpected 1366px horizontal overflow: {overflow_1366}"

            # Expand Engineering Credibility <details> (Section H)
            page.locator("#engineering details summary").click()
            expect(page.locator("#engineering details")).to_contain_text("historical development experiment")
            expect(page.locator("#engineering details")).to_contain_text("not independent holdouts")

            # Full-page desktop capture at 1440px
            page.set_viewport_size({"width": 1440, "height": 900})
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(150)
            page.screenshot(path=str(SCREENSHOT_DIR / "landing_full_desktop.png"), full_page=True)

            # Mobile 390x844 viewport check + captures
            page.set_viewport_size({"width": 390, "height": 844})
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(150)
            overflow_390 = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert overflow_390 <= 2, f"Unexpected 390px horizontal overflow: {overflow_390}"
            page.screenshot(path=str(SCREENSHOT_DIR / "landing_mobile_390.png"))
            page.screenshot(path=str(SCREENSHOT_DIR / "landing_full_mobile.png"), full_page=True)

            # Navigate to /app from live demo button & verify browser refresh on /app
            page.set_viewport_size({"width": 1366, "height": 768})
            page.get_by_role("button", name="Open in /app Cockpit").click()
            expect(page.locator(".shift-bar")).to_be_visible()
            page.reload(wait_until="networkidle")
            expect(page.locator(".shift-bar")).to_be_visible()

            assert console_errors == [], f"Browser console errors: {console_errors}"
            assert page_errors == [], f"Uncaught page errors: {page_errors}"
            assert bad_responses == [], f"Failed HTTP responses: {bad_responses}"

            browser.close()
    finally:
        agent_srv.should_exit = True
        mock_srv.should_exit = True
        agent_thread.join(timeout=3)
        mock_thread.join(timeout=3)

"""Deterministically reorder actual browser fetch completions, using only sample records."""
import json
import threading
import time

import pytest
import uvicorn
from playwright.sync_api import sync_playwright, expect

from agent.config import Settings
from agent.main import create_app
from test_cockpit_playwright import _free_port, _wait_health


@pytest.fixture
def browser_page(tmp_path):
    app = create_app(settings=Settings(llm_provider="stub", cockpit_db_path=str(tmp_path / "browser.db")))
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    worker = threading.Thread(target=server.run, daemon=True); worker.start()
    _wait_health(f"http://127.0.0.1:{port}/health")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1366, "height": 900})
            page.add_init_script("""(() => {
              const realFetch = window.fetch.bind(window);
              window.delayRules = []; window.delayed = false;
              window.fetch = async (...args) => {
                const response = await realFetch(...args);
                const rule = window.delayRules.find(r => String(args[0]).includes(r.part));
                if (rule) { window.delayed = true; await new Promise(r => setTimeout(r, rule.ms)); }
                return response;
              };
            })();""")
            page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
            yield page
            browser.close()
    finally:
        server.should_exit = True; worker.join(4)


def select(page, tid):
    page.get_by_placeholder("Search name, plate, ticket (/)").fill(tid)
    expect(page.locator("section[aria-label='Ticket overview'] .badge.mono").first).to_have_text(tid)


def test_search_response_order(browser_page):
    page = browser_page
    page.evaluate("window.delayRules = [{part:'q=D029',ms:800}]")
    page.get_by_placeholder("Search name, plate, ticket (/)").fill("D029")
    page.wait_for_function("window.delayed")
    select(page, "D032")
    page.wait_for_timeout(950)
    expect(page.locator("section[aria-label='Ticket overview'] .badge.mono").first).to_have_text("D032")


def test_closed_simulator_response_cannot_replace_active_conversation(browser_page):
    page = browser_page
    select(page, "D032")
    record = page.request.get(page.url.split('/app')[0] + "/api/cockpit/threads/D032").json()
    record["snapshot"]["thread_id"] = "SYNTHETIC_CLOSED_RUN"
    page.route("**/api/cockpit/simulate", lambda route: route.fulfill(status=200, json=record))
    page.evaluate("window.delayRules = [{part:'/simulate',ms:900}]")
    page.get_by_role("button", name="New Thread", exact=True).click()
    page.get_by_role("button", name="Run Revora Agent", exact=True).click()
    page.wait_for_function("window.delayed")
    page.get_by_role("button", name="Close simulator", exact=True).click()
    page.wait_for_timeout(1100)
    expect(page.locator("section[aria-label='Ticket overview'] .badge.mono").first).to_have_text("D032")


def test_note_draft_isolation(browser_page):
    page = browser_page
    select(page, "D029")
    page.get_by_label("Internal advisor note").fill("Only customer A should see this draft")
    select(page, "D032")
    expect(page.get_by_label("Internal advisor note")).to_have_value("")


def test_slow_handover_cannot_replace_new_selection(browser_page):
    page = browser_page
    select(page, "D029")
    page.keyboard.press("Tab"); page.locator("body").click(position={"x":5,"y":5})
    page.keyboard.press("h")
    page.evaluate("window.delayRules = [{part:'/handover',ms:900}]")
    page.get_by_role("button", name="Assign to Manager Queue").click()
    page.wait_for_function("window.delayed")
    select(page, "D032")
    page.wait_for_timeout(1100)
    expect(page.locator("section[aria-label='Ticket overview'] .badge.mono").first).to_have_text("D032")


def test_reset_refreshes_same_selected_record(browser_page):
    page = browser_page
    select(page, "D029")
    page.get_by_label("Internal advisor note").fill("RESET_AUDIT_NOTE")
    page.get_by_role("button", name="Save Note", exact=True).click()
    page.get_by_text("RESET_AUDIT_NOTE", exact=False).first.wait_for()
    page.get_by_role("button", name="Reset Demo", exact=False).click()
    expect(page.get_by_text("RESET_AUDIT_NOTE", exact=False)).to_have_count(0)


@pytest.mark.parametrize("second_status", [200, 503])
def test_availability_refresh_clears_stale_reply(browser_page, second_status):
    page = browser_page
    select(page, "D005")
    calls = [0]
    def availability(route):
        calls[0] += 1
        data = dict(anchor_date="2027-01-16", tool_unavailable=False, reserved=False,
                    available_at_lookup_only=True, slots=[], closed_or_missing_dates=[])
        if calls[0] == 1:
            data["slots"] = [dict(slot_id="AUDIT_SLOT", date="2027-01-22", window="evening", available=True, remaining=1)]
        route.fulfill(status=200 if calls[0] == 1 else second_status, json=data)
    page.route("**/api/cockpit/availability?*", availability)
    page.get_by_role("button", name="Fetch Open Slots", exact=True).click()
    expect(page.get_by_label("Customer reply draft")).to_have_value(__import__('re').compile("22"))
    page.get_by_role("button", name="Refresh Open Slots", exact=True).click()
    expect(page.get_by_label("Customer reply draft")).not_to_have_value(__import__('re').compile("22"))


def test_unicode_emoji_evidence_offsets_highlight_exact_occurrence(browser_page):
    """Astral emojis preceding repeated text must not shift Python code-point evidence offsets."""
    page = browser_page
    emoji_text = "🙏 😩 पहले book सुबह कहा था पर अब book शाम चाहिए"
    target = "book"
    second_cp_start = emoji_text.rindex(target)
    second_cp_end = second_cp_start + len(target)

    def _intercept_thread(route):
        resp = route.fetch()
        data = resp.json()
        data["snapshot"]["messages"] = [
            {
                "id": "m1",
                "channel": "whatsapp",
                "sender": "customer",
                "phone": "+919845011223",
                "ts": "2027-01-14T10:00:00+05:30",
                "type": "text",
                "text": emoji_text,
            }
        ]
        data["snapshot"]["supporting_evidence"] = [
            {
                "msg_id": "m1",
                "speaker": "customer",
                "char_start": second_cp_start,
                "char_end": second_cp_end,
                "exact_quote": target,
                "referenced_field": "requested_slot",
                "stance": "supporting",
                "superseded": False,
                "rule_id": "EMOJI_OFFSET_TEST",
            }
        ]
        route.fulfill(status=200, json=data)

    page.route("**/api/cockpit/threads/D029", _intercept_thread)
    select(page, "D029")
    page.get_by_role("button", name="Evidence: Appointment Request", exact=False).first.click()
    mark = page.locator("mark.evidence-highlight").first
    expect(mark).to_have_text(target)
    # Confirm prefix before <mark> still contains "पहले book सुबह" (so SECOND "book" was highlighted!)
    prefix = mark.evaluate("el => el.previousSibling.textContent")
    assert "पहले book सुबह कहा था पर अब " in prefix


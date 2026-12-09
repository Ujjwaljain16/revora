"""Tests for IST temporal resolver and urgency logic."""
from datetime import date
import pytest

from agent.deterministic.temporal import compute_urgency, resolve_temporal_expression


NOW_WED = "2027-01-13T11:00:00+05:30"
NOW_TUE = "2027-01-12T10:00:00+05:30"
NOW_THU = "2027-01-14T11:30:00+05:30"


@pytest.mark.parametrize(
    ("expr", "now_iso", "exp_date", "exp_win"),
    [
        ("2027-01-20 evening", NOW_WED, date(2027, 1, 20), "evening"),
        ("20 tareekh subah", NOW_WED, date(2027, 1, 20), "morning"),
        ("19th Jan afternoon", NOW_WED, date(2027, 1, 19), "afternoon"),
        ("10 फरवरी सुबह", NOW_WED, date(2027, 2, 10), "morning"),
        ("aaj shaam 5 baje", NOW_WED, date(2027, 1, 13), "evening"),
        ("kal subah 10 am", NOW_WED, date(2027, 1, 14), "morning"),
        ("परसों दोपहर", NOW_WED, date(2027, 1, 15), "afternoon"),
        ("Saturday afternoon", NOW_WED, date(2027, 1, 16), "afternoon"),
        ("agle hafte Wednesday subah", "2027-01-15T14:20:00+05:30", date(2027, 1, 20), "morning"),
        ("Next Monday dopahar", NOW_THU, date(2027, 1, 18), "afternoon"),
        ("is Friday nahi next Friday dopahar", NOW_TUE, date(2027, 1, 22), "afternoon"),
    ],
)
def test_valid_temporal_resolutions(expr: str, now_iso: str, exp_date: date, exp_win: str):
    res = resolve_temporal_expression(expr, now_iso=now_iso)
    assert res.resolved_date == exp_date
    assert res.window == exp_win
    assert not res.is_ambiguous
    assert not res.is_past_date
    assert not res.is_invalid_date


def test_past_and_invalid_dates():
    past = resolve_temporal_expression("yesterday morning", now_iso=NOW_WED)
    assert past.is_past_date

    past_iso = resolve_temporal_expression("2027-01-10 morning", now_iso=NOW_WED)
    assert past_iso.is_past_date

    invalid = resolve_temporal_expression("31 Feb morning", now_iso=NOW_WED)
    assert invalid.is_invalid_date

    invalid_iso = resolve_temporal_expression("2027-02-30 evening", now_iso=NOW_WED)
    assert invalid_iso.is_invalid_date


def test_missing_window_and_ambiguity_preserved():
    no_win = resolve_temporal_expression("20 tareekh ko karwa do", now_iso=NOW_WED)
    assert no_win.resolved_date == date(2027, 1, 20)
    assert no_win.window is None
    assert no_win.is_ambiguous
    assert no_win.reason == "missing_window"

    vague = resolve_temporal_expression("next week kabhi bhi", now_iso=NOW_WED)
    assert vague.is_ambiguous

    multi_win = resolve_temporal_expression("tomorrow morning ya afternoon", now_iso=NOW_WED)
    assert multi_win.is_ambiguous

    # On Tuesday, "next Friday" without contrast is ambiguous (Jan 15 vs Jan 22)
    amb_next = resolve_temporal_expression("next Friday morning", now_iso=NOW_TUE)
    assert amb_next.is_ambiguous


def test_deadline_only_does_not_resolve_slot():
    res = resolve_temporal_expression("kal subah tak ready mil jayegi kya", now_iso=NOW_WED, is_deadline_only=True)
    assert res.is_deadline_only
    assert res.resolved_date is None


def test_urgency_rules_and_7_to_9_assumption():
    # Escalation overrides to high
    u, _ = compute_urgency(
        now_iso=NOW_WED,
        requested_date=date(2027, 1, 29),
        insurance_expiry_iso=None,
        intent="complaint",
        escalate=True,
        car_stuck_or_urgent_today=False,
    )
    assert u == "high"

    # 1 day -> high, 3 days -> medium, 8 days -> assumed medium, 12 days -> low
    for delta_day, expected in [(14, "high"), (16, "medium"), (21, "medium"), (25, "low")]:
        u, _ = compute_urgency(
            now_iso=NOW_WED,
            requested_date=date(2027, 1, delta_day),
            insurance_expiry_iso=None,
            intent="service_booking",
            escalate=False,
            car_stuck_or_urgent_today=False,
        )
        assert u == expected

    # Imminent insurance expiry -> high
    u, _ = compute_urgency(
        now_iso="2027-01-15T18:00:00+05:30",
        requested_date=None,
        insurance_expiry_iso="2027-01-16",
        intent="insurance_renewal",
        escalate=False,
        car_stuck_or_urgent_today=False,
    )
    assert u == "high"

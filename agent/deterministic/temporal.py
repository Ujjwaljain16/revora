"""Deterministic temporal & time-window resolver anchored strictly to thread.now (IST)."""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable, Literal, Optional
from zoneinfo import ZoneInfo

from agent.models import MessageInput, TemporalCandidate, UrgencyType

IST = ZoneInfo("Asia/Kolkata")

_WEEKDAYS = {
    "monday": 0, "mon": 0, "सोमवार": 0, "somwar": 0, "somvaar": 0,
    "tuesday": 1, "tue": 1, "tues": 1, "मंगलवार": 1, "mangalwar": 1, "mangalvaar": 1,
    "wednesday": 2, "wed": 2, "बुधवार": 2, "budhwar": 2, "budhvaar": 2,
    "thursday": 3, "thu": 3, "thurs": 3, "गुरुवार": 3, "guruwar": 3, "brihaspatiwar": 3,
    "friday": 4, "fri": 4, "शुक्रवार": 4, "shukrawar": 4, "shukravaar": 4,
    "saturday": 5, "sat": 5, "शनिवार": 5, "shaniwar": 5, "shanivaar": 5,
    "sunday": 6, "sun": 6, "रविवार": 6, "raviwar": 6, "ravivaar": 6,
}

_MONTHS = {
    "jan": 1, "january": 1, "जनवरी": 1,
    "feb": 2, "february": 2, "फरवरी": 2,
    "mar": 3, "march": 3, "मार्च": 3,
    "apr": 4, "april": 4, "अप्रैल": 4,
    "may": 5, "मई": 5,
    "jun": 6, "june": 6, "जून": 6,
    "jul": 7, "july": 7, "जुलाई": 7,
    "aug": 8, "august": 8, "अगस्त": 8,
    "sep": 9, "sept": 9, "september": 9, "सितंबर": 9,
    "oct": 10, "october": 10, "अक्टूबर": 10,
    "nov": 11, "november": 11, "नवंबर": 11,
    "dec": 12, "december": 12, "दिसंबर": 12,
}

_WINDOW_PATTERNS: list[tuple[Literal["morning", "afternoon", "evening"], re.Pattern[str]]] = [
    ("morning", re.compile(r"\b(?:morning|subah|mrng|am)\b|सुबह", re.I)),
    ("afternoon", re.compile(r"\b(?:afternoon|dopahar|dopaher|noon)\b|दोपहर", re.I)),
    ("evening", re.compile(r"\b(?:evening|shaam|sham|evng)\b|शाम", re.I)),
]

_TIME_HINT_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|baje)?\b|(\d{1,2})\s*बजे", re.I)
_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
_DM_DATE_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d{1,2})(?:st|nd|rd|th)?[\s\-]+([A-Za-z\u0900-\u097F]+)(?![A-Za-z0-9\u0900-\u097F])"
)
_DAY_ONLY_RE = re.compile(
    r"(?:\b(\d{1,2})(?:st|nd|rd|th)\b|(?<!phase\s)(?<!sector\s)(?<!gate\s)(?<!block\s)(?<!floor\s)\b(\d{1,2})\s*(?:tareekh|tarikh|ko|kar\s*do|rakh\s*do)\b|(\d{1,2})\s*तारीख)",
    re.I,
)
_VAGUE_DATE_RE = re.compile(r"\b(?:kabhi bhi|anytime|whenever|next week sometime|baad mein)\b", re.I)
_DEADLINE_RE = re.compile(
    r"\b(?:kab tak|ready|mil jayegi|mil jaegi|chahiye|chahie|last date|claim|tab tak|expiry|expire)\b|"
    r"कब तक|मिल जाएगी|मिल जानी चाहिए",
    re.I,
)
_THIS_WEEK_RE = re.compile(
    r"\b(?:this week|is hafte|iss hafte|this weekend|weekend)\b|इस हफ्ते|वीकेंड",
    re.I,
)
_HISTORICAL_RE = re.compile(
    r"\b(?:last service|last time|pichle|pehle|days ago|din ho gaye|days back|had come|kiya tha|karwaya tha|tha)\b|"
    r"पिछले|पहले|दिन हो गए|किया था",
    re.I,
)
_REJECTION_RE = re.compile(
    r"\b(?:nahi ho payega|nahi ho paega|mushkil hai|not possible|can't do|cannot do|won't work|"
    r"no not|nahi,|skip that|drop that|sochke batata|ask my|ask wife|ask husband|confirm later)\b|"
    r"नहीं हो पाएगा|मुश्किल है",
    re.I,
)
_CANCEL_BOOKING_RE = re.compile(
    r"\b(?:cancel\s+(?:(?:the|that|this|my|our)\s+)?(?:booking|appointment|slot|it|kar do|karna)|rehne do|mat book|no longer need)\b|"
    r"कैंसिल|रद्द",
    re.I,
)
_ACCEPTANCE_RE = re.compile(
    r"\b(?:haan|han|ok|okay|theek hai|thik hai|works|done|confirm|kar do|kar dijiye|chalta hai|chalega|chalegi|chal jayega|perfect)\b|"
    r"ठीक है|हाँ|कर दीजिए",
    re.I,
)
_IMMOBILIZED_RE = re.compile(
    r"\b(?:won't start|will not start|not starting|start nahi ho|band ho gayi|stalled|breakdown|"
    r"stranded|towing|tow|stuck on|dead battery|flat tyre|beech road)\b|स्टार्ट नहीं|बंद हो गई|बीच सड़क",
    re.I,
)
_TODAY_TOMORROW_RE = re.compile(
    r"\b(?:today|aaj|tomorrow|tmrw)\b|आज|कल",
    re.I,
)
_WEEKEND_WORD_RE = re.compile(r"\b(?:this\s+)?weekend\b|वीकेंड", re.I)


@dataclass(frozen=True)
class SlotCandidateSpan:
    msg_id: str
    speaker: Literal["customer", "dealer"]
    expression: str
    resolved_date: date
    window: Optional[Literal["morning", "afternoon", "evening"]]
    role: Literal["customer_request", "dealer_proposal", "customer_accepted", "rejected", "historical", "deadline"]


@dataclass(frozen=True)
class SlotRecoveryResult:
    candidates: list[SlotCandidateSpan] = field(default_factory=list)
    active_unique_slot: Optional[SlotCandidateSpan] = None
    ambiguous_multiple: bool = False
    is_withdrawn: bool = False
    has_unaccepted_dealer_offer: bool = False


@dataclass(frozen=True)
class DeadlineSignals:
    deadline_date: Optional[date] = None
    is_this_week: bool = False
    explicit_today_tomorrow: bool = False
    is_immobilized: bool = False


def parse_now_ist(now_iso: str) -> datetime:
    """Parse thread.now into an IST timezone-aware datetime."""
    dt = datetime.fromisoformat(now_iso)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def extract_window(text: str) -> Optional[Literal["morning", "afternoon", "evening"]]:
    """Extract time window from explicit words or clock hours."""
    found: list[Literal["morning", "afternoon", "evening"]] = []
    for win, pat in _WINDOW_PATTERNS:
        if pat.search(text):
            found.append(win)
    if len(set(found)) == 1:
        return found[0]
    if len(set(found)) > 1:
        # Caller can treat multi-window in one phrase (e.g. "morning ya afternoon") as ambiguous
        return None

    for m in _TIME_HINT_RE.finditer(text):
        hr_str = m.group(1) or m.group(4)
        ampm = (m.group(3) or "").lower()
        if not hr_str:
            continue
        hr = int(hr_str)
        if not ampm and not (m.group(4) or "baje" in m.group(0).lower()):
            continue
        if ampm == "pm" and hr < 12:
            hr += 12
        if ampm == "am" and hr == 12:
            hr = 0
        if 6 <= hr < 12:
            return "morning"
        if 12 <= hr < 16:
            return "afternoon"
        if 16 <= hr <= 21:
            return "evening"
    return None


def resolve_temporal_expression(
    expression: str,
    *,
    now_iso: str,
    explicit_iso: Optional[str] = None,
    explicit_window: Optional[Literal["morning", "afternoon", "evening"]] = None,
    is_deadline_only: bool = False,
) -> TemporalCandidate:
    """Resolve date and window strictly relative to thread.now in IST.

    Preserves ambiguity rather than guessing when multiple interpretations exist.
    """
    now_dt = parse_now_ist(now_iso)
    today = now_dt.date()
    low = expression.strip().lower()

    if is_deadline_only and not explicit_iso:
        return TemporalCandidate(
            is_deadline_only=True,
            raw_expression=expression,
            reason="deadline_only",
            rule_id="TEMP_DEADLINE_ONLY",
        )

    window = explicit_window or extract_window(expression)

    # Check if multiple windows offered without selection ("morning, afternoon ya evening?")
    multi_win_hits = sum(1 for _, pat in _WINDOW_PATTERNS if pat.search(expression))
    if explicit_window is None and multi_win_hits > 1:
        return TemporalCandidate(
            is_ambiguous=True,
            reason="multiple_windows_mentioned",
            raw_expression=expression,
            rule_id="TEMP_AMBIGUOUS_WINDOW",
        )

    if _VAGUE_DATE_RE.search(expression) and not explicit_iso:
        return TemporalCandidate(
            window=window,
            is_ambiguous=True,
            reason="vague_timeframe",
            raw_expression=expression,
            rule_id="TEMP_VAGUE_DATE",
        )

    resolved: Optional[date] = None
    rule_id = "TEMP_UNRESOLVED"

    # 1. Explicit ISO date
    iso_source = explicit_iso or expression
    iso_m = _ISO_DATE_RE.search(iso_source)
    if iso_m:
        y, mo, d = int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3))
        try:
            resolved = date(y, mo, d)
            rule_id = "TEMP_EXPLICIT_ISO"
        except ValueError:
            return TemporalCandidate(
                window=window,
                is_invalid_date=True,
                reason="invalid_calendar_date",
                raw_expression=expression,
                rule_id="TEMP_INVALID_DATE",
            )

    # 2. Day + Month name (e.g. "10 Feb", "19th Jan", "10 फरवरी")
    if resolved is None:
        for m in _DM_DATE_RE.finditer(expression):
            day_num = int(m.group(1))
            mon_tok = m.group(2).lower()
            if mon_tok in _MONTHS:
                mon = _MONTHS[mon_tok]
                yr = today.year
                if mon < today.month and (today.month - mon) >= 6:
                    yr += 1
                try:
                    resolved = date(yr, mon, day_num)
                    rule_id = "TEMP_DAY_MONTH"
                except ValueError:
                    return TemporalCandidate(
                        window=window,
                        is_invalid_date=True,
                        reason="invalid_calendar_date",
                        raw_expression=expression,
                        rule_id="TEMP_INVALID_DATE",
                    )
                break

    # 3. Relative keywords (yesterday, today/aaj, tomorrow/kal, day after/parso)
    if resolved is None:
        if re.search(r"\byesterday\b", low):
            resolved = today - timedelta(days=1)
            rule_id = "TEMP_YESTERDAY"
        elif re.search(r"\b(?:today|aaj)\b|आज", expression, re.I):
            resolved = today
            rule_id = "TEMP_TODAY"
        elif re.search(r"\b(?:day after tomorrow|parso|parson)\b|परसों", expression, re.I):
            resolved = today + timedelta(days=2)
            rule_id = "TEMP_PARSO"
        elif re.search(r"\b(?:tomorrow|tmrw|kal)\b|कल", expression, re.I):
            resolved = today + timedelta(days=1)
            rule_id = "TEMP_KAL"

    # 4. Weekday ("Saturday", "next Monday", "agle hafte Wednesday", "is Friday nahi next fri")
    # Evaluated before loose day-of-month numbers so address fragments ("Phase 1", "Gate 2") cannot hijack explicit weekdays.
    if resolved is None:
        wk_alts = "|".join(re.escape(k) for k in sorted(_WEEKDAYS.keys(), key=len, reverse=True))
        wk_matches = list(
            re.finditer(rf"(?<![A-Za-z0-9\u0900-\u097F])({wk_alts})(?![A-Za-z0-9\u0900-\u097F])", low)
        )
        if wk_matches:
            # Prefer last weekday mention when contrast/correction cue appears ("is Friday nahi, next fri")
            chosen_wk_m = (
                wk_matches[-1]
                if len(wk_matches) > 1 and re.search(r"\b(?:nahi|instead|not this|actually|make it|shift|kar do)\b", low)
                else wk_matches[0]
            )
            w_name = chosen_wk_m.group(1)
            w_idx = _WEEKDAYS[w_name]
            days_ahead = (w_idx - today.weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            has_next_week = bool(
                re.search(r"\b(?:next\s+week|agle\s+hafte|agla\s+hafte)\b|अगले हफ्ते", low)
            )
            has_next_prefix = bool(re.search(rf"\bnext\s+{re.escape(w_name)}\b", low))

            explicit_day = re.match(r"\s+(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)\b", low[chosen_wk_m.end():])
            if explicit_day:
                try:
                    resolved = date(today.year,today.month,int(explicit_day.group(1)))
                except ValueError:
                    return TemporalCandidate(is_invalid_date=True,is_ambiguous=True,raw_expression=expression,reason="invalid_calendar_date")
                if resolved.weekday() != w_idx:
                    return TemporalCandidate(is_ambiguous=True,raw_expression=expression,reason="weekday_calendar_date_conflict")
                rule_id = "TEMP_WEEKDAY_EXPLICIT_DAY"
            elif has_next_week:
                next_mon = today + timedelta(days=(7 - today.weekday()))
                resolved = next_mon + timedelta(days=w_idx)
                rule_id = "TEMP_NEXT_WEEK_WEEKDAY"
            elif has_next_prefix:
                if w_idx > today.weekday():
                    if re.search(r"\b(?:nahi|instead|not this)\b", low):
                        resolved = today + timedelta(days=days_ahead + 7)
                        rule_id = "TEMP_NEXT_WEEKDAY_CONTRAST"
                    else:
                        return TemporalCandidate(
                            resolved_date=today + timedelta(days=days_ahead),
                            window=window,
                            is_ambiguous=True,
                            reason="ambiguous_next_weekday_same_vs_following_week",
                            raw_expression=expression,
                            rule_id="TEMP_NEXT_WEEKDAY_AMBIGUOUS",
                        )
                else:
                    resolved = today + timedelta(days=days_ahead)
                    rule_id = "TEMP_NEXT_WEEKDAY"
            else:
                resolved = today + timedelta(days=days_ahead)
                rule_id = "TEMP_WEEKDAY"

    # 5. Day-of-month only (e.g. "20 tareekh", "19th", or correction "20 ko hai usko 21 kar do")
    if resolved is None:
        dm_matches = list(_DAY_ONLY_RE.finditer(expression))
        if dm_matches:
            # Prefer the latest date mention in the clause so in-clause corrections ("20 ko ... 21 kar do") pick the updated date
            dm_m = dm_matches[-1]
            day_val = int(next(g for g in dm_m.groups() if g is not None))
            yr, mo = today.year, today.month
            # If day_val already passed in current month by > 1 day, check next month if close;
            # if exact yesterday or slightly earlier, treat carefully
            if day_val < today.day:
                # Could be next month (e.g. Jan 28 asking for "2nd") vs past date
                if (today.day - day_val) >= 15:
                    mo = 1 if mo == 12 else mo + 1
                    if mo == 1:
                        yr += 1
                else:
                    # Try current month -> will be flagged as past date below
                    pass
            max_day = calendar.monthrange(yr, mo)[1]
            if day_val < 1 or day_val > max_day:
                return TemporalCandidate(
                    window=window,
                    is_invalid_date=True,
                    reason="invalid_day_of_month",
                    raw_expression=expression,
                    rule_id="TEMP_INVALID_DAY",
                )
            resolved = date(yr, mo, day_val)
            rule_id = "TEMP_DAY_OF_MONTH"

    if resolved is None:
        return TemporalCandidate(
            window=window,
            is_ambiguous=True,
            reason="unresolved_date",
            raw_expression=expression,
            rule_id="TEMP_UNRESOLVED",
        )

    if resolved < today:
        return TemporalCandidate(
            resolved_date=resolved,
            window=window,
            is_past_date=True,
            reason="past_date",
            raw_expression=expression,
            rule_id="TEMP_PAST_DATE_REJECTED",
        )

    if window is None:
        return TemporalCandidate(
            resolved_date=resolved,
            window=None,
            is_ambiguous=True,
            reason="missing_window",
            raw_expression=expression,
            rule_id="TEMP_MISSING_WINDOW",
        )

    return TemporalCandidate(
        resolved_date=resolved,
        window=window,
        is_ambiguous=False,
        raw_expression=expression,
        rule_id=rule_id,
    )


def _resolve_date_only_in_clause(clause: str, *, today: date) -> Optional[date]:
    """Resolve explicit/relative/weekday date from a short clause without mutating deadline semantics."""
    # Weekend fallback when used as concrete day target (e.g. "Weekend pe") -> upcoming Saturday
    if _WEEKEND_WORD_RE.search(clause) and not any(w in clause.lower() for w in _WEEKDAYS):
        sat_ahead = (5 - today.weekday()) % 7
        if sat_ahead == 0:
            sat_ahead = 0
        return today + timedelta(days=sat_ahead)

    tc = resolve_temporal_expression(clause, now_iso=datetime.combine(today, datetime.min.time(), tzinfo=IST).isoformat(), explicit_window="morning")
    if tc.is_invalid_date or tc.is_past_date or tc.resolved_date is None:
        return None
    return tc.resolved_date


def _split_clauses(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"[.!?\n]+", text) if c.strip()]


def _split_disjunctive_subclauses(clause: str) -> list[str]:
    """Split explicit alternative dates like 'Saturday morning ya Tuesday evening' without breaking multi-window phrases."""
    parts = [p.strip() for p in re.split(r"\b(?:ya|or)\b|/", clause, flags=re.I) if p.strip()]
    if len(parts) <= 1:
        return [clause]
    # Keep split parts ONLY if at least 2 parts mention distinct weekday/date cues; else keep whole clause
    date_cues = sum(
        1
        for p in parts
        if (_ISO_DATE_RE.search(p) or _DM_DATE_RE.search(p) or _DAY_ONLY_RE.search(p) or any(w in p.lower() for w in _WEEKDAYS))
    )
    return parts if date_cues >= 2 else [clause]


def extract_deadline_signals(messages: Iterable[MessageInput], *, now_iso: str) -> DeadlineSignals:
    """Extract schema-grounded urgency/deadline signals from active customer text."""
    today = parse_now_ist(now_iso).date()
    nearest_deadline: Optional[date] = None
    is_this_week = False
    explicit_today_tmrw = False
    is_immobilized = False

    for msg in messages:
        if msg.sender != "customer":
            continue
        if _IMMOBILIZED_RE.search(msg.text):
            is_immobilized = True
        for clause in _split_clauses(msg.text):
            if _HISTORICAL_RE.search(clause) and not _DEADLINE_RE.search(clause):
                continue
            if _THIS_WEEK_RE.search(clause):
                is_this_week = True
            if _TODAY_TOMORROW_RE.search(clause) and not re.search(r"\byesterday\b|\bkal\s+(?:maine|main|call|baat|aaya|gaya)\b", clause, re.I):
                explicit_today_tmrw = True
            if _DEADLINE_RE.search(clause) or _THIS_WEEK_RE.search(clause):
                cand_d = _resolve_date_only_in_clause(clause, today=today)
                if cand_d is not None and cand_d >= today:
                    if nearest_deadline is None or cand_d < nearest_deadline:
                        nearest_deadline = cand_d

    return DeadlineSignals(
        deadline_date=nearest_deadline,
        is_this_week=is_this_week,
        explicit_today_tomorrow=explicit_today_tmrw,
        is_immobilized=is_immobilized,
    )


def recover_booking_slot_candidates(
    messages: Iterable[MessageInput],
    *,
    now_iso: str,
) -> SlotRecoveryResult:
    """Conservatively scan customer and dealer turns to recover unambiguous active slot requests.

    Distinguishes requested slots from dealer proposals, rejected turns, historical dates,
    deadlines, and cancelled/withdrawn requests.
    """
    msg_list = list(messages)
    today = parse_now_ist(now_iso).date()
    spans: list[SlotCandidateSpan] = []
    dealer_offered: list[SlotCandidateSpan] = []
    customer_accepted_dealer = False
    withdrawn = False

    for msg in msg_list:
        if msg.sender == "customer" and _CANCEL_BOOKING_RE.search(msg.text):
            withdrawn = True

        for raw_clause in _split_clauses(msg.text):
            if _HISTORICAL_RE.search(raw_clause):
                continue
            for clause in _split_disjunctive_subclauses(raw_clause):
                is_deadline = bool(_DEADLINE_RE.search(clause)) and not re.search(
                    r"\b(?:book|slot|aa jaun|aaunga|aunga|karwa|kar do|appointment|pickup|pick up|drop)\b",
                    clause,
                    re.I,
                )
                win = extract_window(clause)
                resolved_d = _resolve_date_only_in_clause(clause, today=today)
                if resolved_d is None:
                    continue

                if msg.sender == "dealer":
                    # Do not classify dealer closed-day notices ("Sunday workshop band rehta hai") as dealer slot offers
                    if re.search(r"\b(?:band\s+rehta|closed|holiday|off\s+rehta|nahi\s+khulta)\b|बंद", clause, re.I):
                        continue
                    sc = SlotCandidateSpan(
                        msg_id=msg.id,
                        speaker="dealer",
                        expression=clause,
                        resolved_date=resolved_d,
                        window=win,
                        role="dealer_proposal",
                    )
                    spans.append(sc)
                    dealer_offered.append(sc)
                    continue

                # Customer clause
                if is_deadline:
                    spans.append(
                        SlotCandidateSpan(
                            msg_id=msg.id,
                            speaker="customer",
                            expression=clause,
                            resolved_date=resolved_d,
                            window=win,
                            role="deadline",
                        )
                    )
                    continue

                rej_m = _REJECTION_RE.search(clause)
                pos_req_after = bool(
                    rej_m
                    and re.search(r"\b(?:kar\s*do|kar\s+dijiye|book|rakh\s*do|shift|next|agle)\b|कर\s*दो", clause[rej_m.end():], re.I)
                )
                if rej_m and not pos_req_after:
                    spans.append(
                        SlotCandidateSpan(
                            msg_id=msg.id,
                            speaker="customer",
                            expression=clause,
                            resolved_date=resolved_d,
                            window=win,
                            role="rejected",
                        )
                    )
                    continue

                spans.append(
                    SlotCandidateSpan(
                        msg_id=msg.id,
                        speaker="customer",
                        expression=clause,
                        resolved_date=resolved_d,
                        window=win,
                        role="customer_request",
                    )
                )
                withdrawn = False

        # Check if customer explicitly accepted a previously offered dealer slot without repeating date
        if msg.sender == "customer" and dealer_offered:
            low = msg.text.lower()
            if _ACCEPTANCE_RE.search(low) and not _REJECTION_RE.search(low):
                customer_accepted_dealer = True

    active: list[SlotCandidateSpan] = [
        s for s in spans if s.role == "customer_request" and s.window is not None
    ]
    # Remove any customer request if a later clause in a customer message rejected it
    rejected_pairs = {(s.resolved_date, s.window) for s in spans if s.role == "rejected"}
    active = [s for s in active if (s.resolved_date, s.window) not in rejected_pairs]

    # Deduplicate by (date, window) keeping latest msg order
    uniq: dict[tuple[date, Optional[str]], SlotCandidateSpan] = {}
    for s in active:
        uniq[(s.resolved_date, s.window)] = s
    unique_active = list(uniq.values())

    if withdrawn:
        return SlotRecoveryResult(
            candidates=spans,
            active_unique_slot=None,
            ambiguous_multiple=False,
            is_withdrawn=True,
            has_unaccepted_dealer_offer=bool(dealer_offered) and not customer_accepted_dealer,
        )

    # Check if customer ended by declining dealer offer without stating a new replacement
    last_cust = next((m for m in reversed(msg_list) if m.sender == "customer"), None)
    if (
        len(unique_active) == 0
        and dealer_offered
        and customer_accepted_dealer
        and len(dealer_offered) == 1
        and dealer_offered[0].window is not None
    ):
        acc = SlotCandidateSpan(
            msg_id=dealer_offered[0].msg_id,
            speaker="dealer",
            expression=dealer_offered[0].expression,
            resolved_date=dealer_offered[0].resolved_date,
            window=dealer_offered[0].window,
            role="customer_accepted",
        )
        unique_active = [acc]

    last_cust_has_request = last_cust is not None and any(
        s.msg_id == last_cust.id and s.role == "customer_request" for s in spans
    )
    return SlotRecoveryResult(
        candidates=spans,
        active_unique_slot=unique_active[0] if len(unique_active) == 1 else None,
        ambiguous_multiple=len(unique_active) > 1,
        is_withdrawn=False,
        has_unaccepted_dealer_offer=(
            bool(dealer_offered)
            and not customer_accepted_dealer
            and not last_cust_has_request
            and last_cust is not None
            and bool(_REJECTION_RE.search(last_cust.text))
        ),
    )


def compute_urgency(
    *,
    now_iso: str,
    requested_date: Optional[date],
    insurance_expiry_iso: Optional[str],
    intent: str,
    escalate: bool,
    car_stuck_or_urgent_today: bool,
    llm_urgency_cue: Optional[UrgencyType] = None,
    unresolved_slot_date: Optional[date] = None,
    deadline_date: Optional[date] = None,
    is_this_week: bool = False,
    is_immobilized: bool = False,
    days_7_to_9_policy: UrgencyType = "medium",
) -> tuple[UrgencyType, str]:
    """Compute urgency deterministically from schema rules.

    Assumes days 7-9 (unspecified in ticket.schema.json) map to `days_7_to_9_policy` ('medium').
    """
    if escalate:
        return "high", "RULE_URGENCY_ESCALATION_HIGH"
    if is_immobilized:
        return "high", "RULE_URGENCY_IMMOBILIZED"

    today = parse_now_ist(now_iso).date()
    effective_date = requested_date or unresolved_slot_date or deadline_date

    # Guard against over-predicting high urgency when customer explicitly stated a >=2 day slot/deadline without breakdown
    if car_stuck_or_urgent_today and (effective_date is None or (effective_date - today).days <= 1):
        return "high", "RULE_URGENCY_STUCK_OR_TODAY"

    if intent == "insurance_renewal" and insurance_expiry_iso:
        try:
            exp_d = date.fromisoformat(insurance_expiry_iso)
            exp_delta = (exp_d - today).days
            if exp_delta <= 1:
                return "high", "RULE_URGENCY_INSURANCE_IMMINENT"
            if 2 <= exp_delta <= 6 and effective_date is None:
                effective_date = exp_d
        except ValueError:
            pass

    if effective_date is not None:
        delta = (effective_date - today).days
        if delta <= 1:
            return "high", "RULE_URGENCY_DATE_0_1D"
        if 2 <= delta <= 6:
            return "medium", "RULE_URGENCY_DATE_2_6D"
        if 7 <= delta <= 9:
            return days_7_to_9_policy, "RULE_URGENCY_DATE_7_9D_ASSUMPTION"
        return "low", "RULE_URGENCY_DATE_10D_PLUS"

    if is_this_week:
        return "medium", "RULE_URGENCY_THIS_WEEK"

    if llm_urgency_cue is not None:
        return llm_urgency_cue, "RULE_URGENCY_SEMANTIC_CUE"

    return "low", "RULE_URGENCY_DEFAULT_LOW"

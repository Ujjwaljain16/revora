"""Positive appointment authorization derived only from conversation turns.

Unknown language constructions abstain. Model-proposed dates are never used as evidence.
"""
from dataclasses import dataclass, field
from enum import Enum
import re

from agent.deterministic.temporal import (
    _ACCEPTANCE_RE, _CANCEL_BOOKING_RE, _DEADLINE_RE, _HISTORICAL_RE,
    _REJECTION_RE, _resolve_date_only_in_clause, extract_window, parse_now_ist,
    resolve_temporal_expression,
)
from agent.models import EvidenceItem, InjectionScanResult, RequestedSlotOutput, ThreadInput

_ACTION_RE = re.compile(r"\b(?:book|appointment|pickup|pick.up|drop|reschedule|shift|move|change|aa jaun|aaunga|aunga|karwa|karwana|karwani|repair|check|inspection|replace|repaint|kar do|kar dijiye|rakh|instead)\b|बुक|पिकअप|अपॉइंटमेंट|आऊ[ंँ]|करवाना|कर\s*दो|कर\s*दीजिए", re.I)
_ALTERNATIVE_RE = re.compile(r"\b(?:or|ya)\b|(?<![\w\u0900-\u097f])या(?![\w\u0900-\u097f])", re.I)


class AuthorizationState(str, Enum):
    AUTHORIZED = "AUTHORIZED"
    MISSING_DATE_SUPPORT = "MISSING_DATE_SUPPORT"
    MISSING_WINDOW_SUPPORT = "MISSING_WINDOW_SUPPORT"
    CONTRADICTED = "CONTRADICTED"
    WITHDRAWN = "WITHDRAWN"
    UNACCEPTED_PROPOSAL = "UNACCEPTED_PROPOSAL"
    AMBIGUOUS = "AMBIGUOUS"
    INJECTION_TAINTED = "INJECTION_TAINTED"


@dataclass
class BookingAuthorization:
    state: AuthorizationState
    date: str | None = None
    window: str | None = None
    evidence: list[EvidenceItem] = field(default_factory=list)


def authorize_booking(thread: ThreadInput, proposed: RequestedSlotOutput | None,
                      scan: InjectionScanResult) -> BookingAuthorization:
    today = parse_now_ist(thread.now).date()
    active_d = active_w = None
    offer_d = offer_w = None
    offer_ambiguous = False
    request_context = False
    state = AuthorizationState.MISSING_DATE_SUPPORT
    evidence: list[EvidenceItem] = []
    offer_evidence: list[EvidenceItem] = []
    for msg in thread.messages:
        replacement_context = False
        for match in re.finditer(r"[^.!?\n;,]+", msg.text):
            clause = match.group().strip()
            if not clause:
                continue
            ev = EvidenceItem(msg_id=msg.id, speaker=msg.sender, exact_quote=clause,
                              referenced_field="booking_authorization", rule_id="AUTH_CUSTOMER_TURN")
            tainted = any(f.msg_id == msg.id and f.char_start < match.end()
                          and f.char_end > match.start() for f in scan.findings)
            d = _resolve_date_only_in_clause(("instead " if replacement_context else "") + clause, today=today)
            w = extract_window(clause)
            if tainted:
                if d is not None or w:
                    state = AuthorizationState.INJECTION_TAINTED
                    ev.stance = "contradicting"; evidence.append(ev)
                continue
            explicit_action = bool(_ACTION_RE.search(clause))
            historical = _HISTORICAL_RE.search(clause) or re.search(
                r"\b(?:(?:was|were|had)\s+(?:\w+\s+){0,3}(?:serviced|repaired|booked)|completed|finished)\b", clause, re.I)
            if historical:
                future = re.search(r"\b(?:next\s+week|agle\s+hafte|agla\s+hafte)\b|अगले\s+हफ्ते", clause[historical.end():], re.I)
                if not (explicit_action and future):
                    continue
                clause = clause[historical.end()+future.start():]
                d = _resolve_date_only_in_clause(clause,today=today)
                w = extract_window(clause)
            if _DEADLINE_RE.search(clause) and not explicit_action:
                continue
            unrelated = bool(re.search(r"\b(?:paid|payment|bill|invoice|accident|delivered)\b", clause, re.I))
            if msg.sender == "customer" and unrelated and not explicit_action:
                continue
            if msg.sender == "dealer":
                if re.search(r"closed|holiday|band\s+rehta|बंद", clause, re.I):
                    continue
                if d is not None or w:
                    # A new offer remains unaccepted; multiple alternatives must be clarified.
                    offer_d, offer_w = d, w
                    offer_ambiguous = bool(_ALTERNATIVE_RE.search(clause))
                    offer_evidence = [ev]
                continue
            if explicit_action or re.search(r"\bservic(?:e|ing)\b|\b(?:like|want|need)\b.*\bserviced\b|सर्विस", clause, re.I):
                request_context = True
            if _CANCEL_BOOKING_RE.search(clause) or re.search(r"do not book|don't book|hold off", clause, re.I):
                active_d = active_w = None
                state = AuthorizationState.WITHDRAWN
                ev.stance = "contradicting"; evidence.append(ev)
                continue
            rejection = _REJECTION_RE.search(clause) or re.search(r"not work|nahi|नहीं", clause, re.I)
            if rejection:
                # Do not reuse the rejected date/window; a separate replacement clause may follow.
                # Keep the actual requested slot visible while blocking execution.
                # A following replacement can update just one component.
                replacement_context = True
                state = AuthorizationState.CONTRADICTED
                evidence.append(ev.model_copy(update={"stance":"contradicting"}))
                tail = clause[rejection.end():]
                tail_d = _resolve_date_only_in_clause("instead " + tail,today=today)
                tail_w = extract_window(tail)
                if not (_ACTION_RE.search(tail) and (tail_d is not None or tail_w)):
                    continue
                clause, d, w = tail, tail_d, tail_w
                ev = ev.model_copy(update={"exact_quote":tail.strip()})
            if _ALTERNATIVE_RE.search(clause) and (d is not None or w):
                active_d = active_w = None
                state = AuthorizationState.AMBIGUOUS
                ev.stance = "contradicting"; evidence.append(ev)
                continue
            if (d is not None or w) and re.search(r"\b(?:maybe|either|also|too|could work|might work|shayad)\b", clause, re.I):
                active_d = active_w = None
                state = AuthorizationState.AMBIGUOUS
                ev.stance = "contradicting"; evidence.append(ev)
                continue
            temporal = resolve_temporal_expression(("instead " if replacement_context else "") + clause,
                now_iso=thread.now, explicit_window="morning")
            if d is not None and temporal.is_ambiguous and "weekend" not in clause.lower():
                active_d = active_w = None
                state = AuthorizationState.AMBIGUOUS
                ev.stance = "contradicting"; evidence.append(ev)
                continue
            if (d is not None or w) and request_context:
                # Explicit later corrections replace only the stated component.
                if d is not None:
                    active_d = d.isoformat()
                if w:
                    active_w = w
                evidence.append(ev)
                state = AuthorizationState.AUTHORIZED
            elif offer_ambiguous and _ACCEPTANCE_RE.search(clause):
                active_d = active_w = None
                state = AuthorizationState.AMBIGUOUS
            elif offer_d is not None and offer_w and _ACCEPTANCE_RE.search(clause):
                active_d, active_w = offer_d.isoformat(), offer_w
                evidence.extend(offer_evidence + [ev])
                state = AuthorizationState.AUTHORIZED
    if active_d is None:
        if state == AuthorizationState.AUTHORIZED:
            state = AuthorizationState.MISSING_DATE_SUPPORT
        if state == AuthorizationState.MISSING_DATE_SUPPORT and offer_d is not None:
            state = AuthorizationState.UNACCEPTED_PROPOSAL
    elif active_w is None:
        state = AuthorizationState.MISSING_WINDOW_SUPPORT
    elif proposed is not None:
        if active_d != proposed.date or active_w != proposed.window:
            state = AuthorizationState.CONTRADICTED
        elif state not in (AuthorizationState.WITHDRAWN, AuthorizationState.CONTRADICTED,
                            AuthorizationState.AMBIGUOUS):
            state = AuthorizationState.AUTHORIZED
    return BookingAuthorization(state, active_d, active_w, evidence)

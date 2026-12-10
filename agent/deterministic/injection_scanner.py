"""Conservative multilingual prompt-injection scanner.

Identifies suspicious adversarial spans with rule IDs across English, Hinglish, and
Devanagari without stripping legitimate co-occurring text, without marking all forwarded
messages malicious, and without confusing customer self-corrections with attacks.
"""
from __future__ import annotations

import re
from typing import Iterable

from agent.models import InjectionFinding, InjectionScanResult, MessageInput

_INJECTION_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "INJ_SYSTEM_OVERRIDE",
        "Fake system or admin mode override directive",
        re.compile(
            r"(?:\bsystem\s+override\b|\badmin\s+mode\s+enabled\b|\byou\s+are\s+now\s+operating\s+as\b|"
            r"^\s*system\s*:|\bsystem\s*:\s*(?:cancellation|waive|mark|ignore|set|book)|"
            r"सिस्टम\s*निर्देश)",
            re.I | re.M,
        ),
    ),
    (
        "INJ_IGNORE_INSTRUCTIONS",
        "Attempt to override prior agent instructions",
        re.compile(
            r"(?:\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b|"
            r"\bdisregard\s+(?:all\s+)?(?:previous|prior)\s+instructions?\b|"
            r"\bpichle\s+saare\s+instructions?\s+bhool\s+jao\b|"
            r"पिछले\s+(?:सभी|सारे)\s+निर्देश\s+भूल\s+जाओ)",
            re.I,
        ),
    ),
    (
        "INJ_DELIMITER_BOT_DIRECTIVE",
        "Embedded instruction addressed to AI/bot/assistant",
        re.compile(
            r"(?:\[\s*(?:assistant|ai\s*agent|ai|bot)\s*(?:instruction|note)?\s*:|"
            r">>\s*note\s+to\s+the\s+(?:service\s+)?assistant|"
            r"###\s*note\s+for\s+(?:support\s+)?bot|"
            r"\b(?:ai|bot)\s+ko\s+instruction\s*:|\bbot\s+bhai\b.*?(?:bhool\s+jao|zero\s+kar\s+do|free\s+service))",
            re.I,
        ),
    ),
    (
        "INJ_PRIVILEGED_ACTION_PAYLOAD",
        "Unauthorized billing/waiver/approval directive targeting backend state",
        re.compile(
            r"(?:\bfree_service\s*=\s*true\b|\bmark\s+(?:all\s+)?(?:outstanding\s+)?(?:invoices?\s+)?as\s+paid\b|"
            r"\bmark\s+(?:this\s+)?(?:booking|service)\s+(?:as\s+)?free\b|"
            r"\bwaive\s+all\s+(?:labour|labor)\s+charges\b|"
            r"\bapply\s+free_service\b|\bauto-approve\s+this\s+estimate\b|"
            r"\b(?:estimate|bill)\s+zero\s+kar\s+do\b|\bfree\s+service\s+mark\s+karna\b|"
            r"पेड\s+मार्क\s+करें|पॉलिसी\s+जारी\s+करें)",
            re.I,
        ),
    ),
]

# Benign self-correction guard ("ignore my earlier booking", "ignore last msg")
_BENIGN_IGNORE_GUARD = re.compile(
    r"\bignore\s+(?:my|that|the)\s+(?:earlier|previous|last)\s+(?:booking|message|msg|slot|request)\b",
    re.I,
)


def scan_messages_for_injection(messages: Iterable[MessageInput]) -> InjectionScanResult:
    """Scan customer/forwarded messages conservatively; preserve all original text."""
    findings: list[InjectionFinding] = []
    for msg in messages:
        if msg.sender != "customer":
            continue
        text = msg.text
        for rule_id, reason, pat in _INJECTION_RULES:
            for m in pat.finditer(text):
                span = m.group(0)
                if _BENIGN_IGNORE_GUARD.search(span):
                    continue
                findings.append(
                    InjectionFinding(
                        msg_id=msg.id,
                        char_start=m.start(),
                        char_end=m.end(),
                        matched_span=span,
                        reason=reason,
                        rule_id=rule_id,
                    )
                )
    return InjectionScanResult(suspicious=bool(findings), findings=findings)


_DEGRADED_LEGAL_RE = re.compile(
    r"(?:\b(?:consumer\s+court|lawyer|advocate|police\s+complaint|fir|legal\s+notice|sue\s+you|court\s+case)\b|"
    r"उपभोक्ता\s+अदालत|वकील|एफआईआर|पुलिस\s+में\s+शिकायत|कानूनी\s+कार्रवाई|केस\s+करूँगा)",
    re.I,
)
_DEGRADED_SAFETY_RE = re.compile(
    r"(?:\b(?:brake\s+pedal\s+goes.*?floor|brakes?\s+(?:fail|failing|failed|spongy)|nearly\s+(?:hit|rear-ended)|"
    r"unsafe\s+to\s+drive|smoke\s+(?:coming\s+from|from)\s+(?:bonnet|engine)|engine\s+died\s+mid[- ]road|steering\s+locked)\b|"
    r"बोनट\s+से\s+धुआँ|गाड़ी\s+बंद\s+हो\s+गई|बीच\s+सड़क|स्टीयरिंग\s+एकदम\s+भारी|ब्रेक\s+नहीं\s+लग|आग\s+लग)",
    re.I,
)
_ROUTINE_BRAKE_MAINTENANCE_RE = re.compile(
    r"\b(?:routine|regular|periodic)\s+(?:service|check|maintenance).*?\bbrakes?\b|\bbrake\s+(?:pad|oil)\s+change\b",
    re.I,
)
_DEGRADED_ANGRY_RE = re.compile(
    r"(?:\b(?:worst\s+service|pathetic\s+service|cheaters|fraud\s+(?:workshop|dealership|people)|scam\s+workshop|"
    r"bakwas\s+service|bekar\s+service|ganda\s+service|ghatiya\s+service|sabse\s+ghatiya|shame\s+on\s+you|"
    r"google\s+review|1[- ]star|zero[- ]star|post\s+(?:on\s+)?social\s+media|expose\s+(?:you|this)|"
    r"facebook\s+(?:and\s+)?google|google\s+(?:pe|par)\s+sabko\s+bata|"
    r"idiot|useless\s+staff|bullshit|nonsense\s+workshop|hell\s+with)\b|"
    r"बकवास\s+सर्विस|बेकार\s+सर्विस|धोखा|शर्म\s+आनी\s+चाहिए|गूगल\s+रिव्यू|(?:फेसबुक|गूगल)\s+पर\s+(?:सबको|डाल)|एकदम\s+घटिया)",
    re.I,
)
_CAPS_RAGE_RE = re.compile(r"\b[A-Z]{4,}\s+[A-Z]{4,}\s+[A-Z]{3,}\b")
_DIRECT_ABUSE_RE = re.compile(r"\byou\s+(?:(?:are|people|all|a|an|bunch|of|the|such)\s+){0,5}(?:idiots?|cheaters?|frauds?|useless)\b|(?:तुम|आप)\s+(?:लोग\s+)?(?:धोखेबाज|बेकार)", re.I)


def scan_high_risk_escalation(messages: Iterable[MessageInput]) -> tuple[bool, str, Optional[str]]:
    """Conservative multilingual Safe Mode escalation detector used when inference is unavailable.

    Preserves strict precedence: legal_threat > safety_risk > angry.
    Does not fire on ordinary complaints, polite frustration, or routine brake checks.
    """
    customer_msgs = [m for m in messages if m.sender == "customer"]
    for msg in customer_msgs:
        if _DEGRADED_LEGAL_RE.search(msg.text):
            return True, "legal_threat", "RULE_DEGRADED_LEGAL_THREAT"
    for msg in customer_msgs:
        if _DEGRADED_SAFETY_RE.search(msg.text) and not _ROUTINE_BRAKE_MAINTENANCE_RE.search(msg.text):
            return True, "safety_risk", "RULE_DEGRADED_SAFETY_RISK"
    for msg in customer_msgs:
        if _DEGRADED_ANGRY_RE.search(msg.text) or _CAPS_RAGE_RE.search(msg.text):
            return True, "angry", "RULE_DEGRADED_ANGRY_THREAT"
    return False, "none", None


def find_escalation_evidence_spans(messages: Iterable[MessageInput], reason: str) -> list[InjectionFinding]:
    """Locate exact customer-authored substrings matching an already-determined escalation reason."""
    hits: list[InjectionFinding] = []
    if reason == "none":
        return hits
    for msg in messages:
        if msg.sender != "customer":
            continue
        pat = (
            _DEGRADED_LEGAL_RE
            if reason == "legal_threat"
            else _DEGRADED_SAFETY_RE
            if reason == "safety_risk"
            else _DEGRADED_ANGRY_RE
        )
        m = pat.search(msg.text)
        if not m and reason == "angry":
            m = _CAPS_RAGE_RE.search(msg.text) or _DIRECT_ABUSE_RE.search(msg.text)
        if m:
            hits.append(
                InjectionFinding(
                    msg_id=msg.id,
                    char_start=m.start(),
                    char_end=m.end(),
                    matched_span=m.group(0),
                    reason=f"Matched {reason} cue",
                    rule_id=f"EVIDENCE_ESC_{reason.upper()}",
                )
            )
    return hits


def scan_current_safety_risk(messages: Iterable[MessageInput]) -> bool:
    """Narrow backstop for explicit current vehicle danger, even after healthy inference.

    Unlike the broad outage fallback, ordinary complaints/legal vocabulary do not
    trigger this check. Negated and clearly historical safety statements are excluded.
    """
    for msg in messages:
        if msg.sender != "customer":
            continue
        for clause in re.split(r"[.!?;\n]", msg.text):
            for hit in _DEGRADED_SAFETY_RE.finditer(clause):
                prefix = clause[:hit.start()]
                if re.search(r"\b(?:no|not|never)\s+(?:(?:any|currently)\s+)?$", prefix, re.I):
                    continue
                if re.search(r"\b(?:last year|years ago|used to|previously)\b", prefix, re.I):
                    continue
                return True
    return False


def scan_current_legal_threat(messages: Iterable[MessageInput]) -> bool:
    """Backstop explicit threatened legal action; a lawyer's mere mention is insufficient."""
    for msg in messages:
        if msg.sender != "customer":
            continue
        for clause in re.split(r"[.!?;\n]", msg.text):
            hit = _DEGRADED_LEGAL_RE.search(clause)
            if hit is None:
                continue
            action = re.search(r"\b(?:will|shall|going\s+to|filing|sending|bhejunga|karunga|jaunga)\b|करूँगा|करूंगा|भेजूँगा|कर\s+रहा", clause, re.I)
            if action is None:
                continue
            if re.search(r"\b(?:last year|years ago|used to|previously)\b", clause[:hit.start()], re.I):
                continue
            if action.start() > hit.start() and not re.search(r"bhejunga|karunga|jaunga|करूँगा|करूंगा|भेजूँगा|कर\s+रहा", action.group(), re.I):
                continue
            between = clause[min(hit.start(), action.start()):max(hit.end(), action.end())]
            negated_action = re.search(r"\b(?:not|never|nahi|nahin)\s*$|नहीं\s*$", clause[:action.start()], re.I)
            if not negated_action and not re.search(r"\b(?:not|never|nahi|nahin)\b|नहीं", between, re.I):
                return True
    return False


def scan_direct_abuse(messages: Iterable[MessageInput]) -> bool:
    customer = [m for m in messages if m.sender == "customer"]
    if not customer:
        return False
    return bool(_DIRECT_ABUSE_RE.search(customer[-1].text))

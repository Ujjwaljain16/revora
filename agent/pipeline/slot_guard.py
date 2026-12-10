"""SlotGuard — lightweight counter-evidence validation for booking & sales proposals."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from agent.deterministic.temporal import (
    SlotRecoveryResult,
    _CANCEL_BOOKING_RE,
    _DEADLINE_RE,
    _REJECTION_RE,
)
from agent.models import (
    EvidenceItem,
    InjectionScanResult,
    RequestedSlotOutput,
    SemanticProposal,
    ThreadInput,
)

_SALES_WITHDRAWAL_RE = re.compile(
    r"(?:\b(?:drop(?:ped)?\s+(?:the\s+)?(?:exchange|new\s*car|warranty|accessories|plan)|"
    r"plan\s+(?:drop|cancel|cancelled)|"
    r"not\s+interested\s+(?:anymore|now)|"
    r"abhi\s+(?:nahi|rehne\s+do|mat\s+bhejo)|"
    r"(?:warranty|accessories|exchange|new\s+car)\s+(?:abhi\s+)?(?:nahi|chahiye\s+nahi|nahi\s+lena|cancel|skip)|"
    r"baad\s+mein\s+dekhenge)\b|"
    r"अभी\s+नहीं|रहने\s+दो|प्लान\s+कैंसिल)",
    re.I,
)

_BOOKING_ACTION_VERBS_RE = re.compile(
    r"\b(?:book|slot|aa jaun|aaunga|aunga|karwa|kar do|appointment|pickup|pick up|drop|reschedule|shift)\b",
    re.I,
)


@dataclass
class SlotGuardDecision:
    allow_booking: bool = True
    clear_requested_slot: bool = False
    needs_human_override: bool = False
    drop_sales_lead: bool = False
    contradictions: list[str] = field(default_factory=list)
    evidence_items: list[EvidenceItem] = field(default_factory=list)


def evaluate_slot_guard(
    *,
    thread: ThreadInput,
    proposal: SemanticProposal,
    requested_slot: Optional[RequestedSlotOutput],
    recovery: SlotRecoveryResult,
    inj_scan: InjectionScanResult,
    sales_quote_verified: Optional[EvidenceItem],
) -> SlotGuardDecision:
    """Validate proposed slot & sales actions against structural counter-evidence."""
    decision = SlotGuardDecision()
    cust_msgs = [m for m in thread.messages if m.sender == "customer"]

    # 1. Supporting vs contradicting checks for requested_slot / booking
    if requested_slot is not None:
        target_d = date.fromisoformat(requested_slot.date)

        # 1a. Check if target slot came strictly from a dealer proposal WITHOUT customer confirmation
        matching_dealer = [
            s for s in recovery.candidates if s.speaker == "dealer" and s.resolved_date == target_d and s.window == requested_slot.window
        ]
        matching_cust = [
            s
            for s in recovery.candidates
            if s.speaker == "customer"
            and s.role in ("customer_request", "customer_accepted")
            and s.resolved_date == target_d
            and (s.window is None or s.window == requested_slot.window)
        ]
        matching_accepted = [
            s
            for s in recovery.candidates
            if s.role == "customer_accepted"
            and s.resolved_date == target_d
            and s.window == requested_slot.window
        ]

        if matching_dealer and not matching_cust and not matching_accepted:
            decision.allow_booking = False
            decision.clear_requested_slot = True
            decision.needs_human_override = True
            decision.contradictions.append("unaccepted_dealer_proposal")
            decision.evidence_items.append(
                EvidenceItem(
                    msg_id=matching_dealer[-1].msg_id,
                    speaker="dealer",
                    exact_quote=matching_dealer[-1].expression,
                    referenced_field="booking",
                    stance="contradicting",
                    rule_id="SLOTGUARD_UNACCEPTED_DEALER_PROPOSAL",
                )
            )

        # 1b. Check if customer rejected or declined alternatives after requesting
        if recovery.is_withdrawn or (
            cust_msgs and _CANCEL_BOOKING_RE.search(cust_msgs[-1].text)
        ):
            decision.allow_booking = False
            decision.clear_requested_slot = True
            decision.contradictions.append("booking_withdrawn_or_cancelled")
            decision.evidence_items.append(
                EvidenceItem(
                    msg_id=cust_msgs[-1].id if cust_msgs else None,
                    speaker="customer" if cust_msgs else "rule",
                    exact_quote=cust_msgs[-1].text[:160] if cust_msgs else None,
                    referenced_field="booking",
                    stance="contradicting",
                    rule_id="SLOTGUARD_WITHDRAWN_OR_CANCELLED",
                )
            )
        elif (
            recovery.has_unaccepted_dealer_offer
            and not matching_cust
            and not (cust_msgs and _BOOKING_ACTION_VERBS_RE.search(cust_msgs[-1].text))
        ):
            decision.allow_booking = False
            decision.needs_human_override = True
            decision.contradictions.append("customer_declined_alternative_paused")
            if cust_msgs:
                decision.evidence_items.append(
                    EvidenceItem(
                        msg_id=cust_msgs[-1].id,
                        speaker="customer",
                        exact_quote=cust_msgs[-1].text[:160],
                        referenced_field="booking",
                        stance="contradicting",
                        rule_id="SLOTGUARD_PAUSED_AT_REJECTION",
                    )
                )

        # 1c. Check if all matching customer clauses for target_d were deadline-only (no booking request)
        matching_deadlines = [
            s for s in recovery.candidates if s.role == "deadline" and s.resolved_date == target_d
        ]
        if matching_deadlines and not matching_cust and not matching_accepted:
            decision.allow_booking = False
            decision.clear_requested_slot = True
            decision.contradictions.append("deadline_only_not_booking")
            decision.evidence_items.append(
                EvidenceItem(
                    msg_id=matching_deadlines[-1].msg_id,
                    speaker="customer",
                    exact_quote=matching_deadlines[-1].expression,
                    referenced_field="requested_slot",
                    stance="contradicting",
                    rule_id="SLOTGUARD_DEADLINE_NOT_BOOKING",
                )
            )

        # 1d. Check if booking slot phrase exists strictly inside an injection-flagged block/clause
        if inj_scan.suspicious:
            expr = (proposal.slot_raw_expression or "").strip().lower()
            if expr:
                tainted_hits = 0
                clean_hits = 0
                for msg_obj in cust_msgs:
                    msg_findings = [f for f in inj_scan.findings if f.msg_id == msg_obj.id]
                    for clause in re.split(r"[.!?\n]+", msg_obj.text):
                        cl_low = clause.lower()
                        if expr not in cl_low:
                            continue
                        # Check if this sentence/bracket contains any injection finding span
                        has_inj = any(f.matched_span.lower() in cl_low for f in msg_findings)
                        if has_inj:
                            tainted_hits += 1
                        else:
                            clean_hits += 1
                if tainted_hits > 0 and clean_hits == 0:
                    first_f = inj_scan.findings[0]
                    decision.allow_booking = False
                    decision.clear_requested_slot = True
                    decision.needs_human_override = True
                    decision.contradictions.append("slot_from_injection_span")
                    decision.evidence_items.append(
                        EvidenceItem(
                            msg_id=first_f.msg_id,
                            speaker="customer",
                            char_start=first_f.char_start,
                            char_end=first_f.char_end,
                            exact_quote=first_f.matched_span,
                            referenced_field="booking",
                            stance="contradicting",
                            rule_id="SLOTGUARD_INJECTION_TAINTED_SLOT",
                        )
                    )

        # 1e. Record supporting customer provenance when SlotGuard passes cleanly
        if decision.allow_booking and matching_cust:
            sup = matching_cust[-1]
            decision.evidence_items.append(
                EvidenceItem(
                    msg_id=sup.msg_id,
                    speaker="customer",
                    exact_quote=sup.expression,
                    referenced_field="requested_slot",
                    stance="supporting",
                    rule_id="SLOTGUARD_CUSTOMER_SLOT_VERIFIED",
                )
            )

    # 2. Check for explicit customer pause / unresolved rejection in last turn even if customer repeated no date
    if requested_slot is not None and decision.allow_booking and cust_msgs:
        target_d2 = date.fromisoformat(requested_slot.date)
        has_cust_support = any(
            s.speaker == "customer"
            and s.role in ("customer_request", "customer_accepted")
            and s.resolved_date == target_d2
            and (s.window is None or s.window == requested_slot.window)
            for s in recovery.candidates
        )
        last_txt = cust_msgs[-1].text
        if not has_cust_support and _REJECTION_RE.search(last_txt) and not _BOOKING_ACTION_VERBS_RE.search(last_txt):
            # Customer declined / said "will think and let you know" without any customer support for target_d2
            has_dealer_offer = any(s.speaker == "dealer" for s in recovery.candidates)
            if has_dealer_offer and any(
                s.speaker == "dealer" and s.resolved_date == target_d2
                for s in recovery.candidates
            ):
                decision.allow_booking = False
                decision.clear_requested_slot = True
                decision.needs_human_override = True
                decision.contradictions.append("paused_on_dealer_offer")

    # 3. Sales lead withdrawal detection (checks turns at or after verified quote turn)
    if proposal.sales_is_lead and sales_quote_verified is not None:
        quote_msg_id = sales_quote_verified.msg_id
        seen_quote_turn = quote_msg_id is None
        for m in cust_msgs:
            if m.id == quote_msg_id:
                seen_quote_turn = True
                # Check if same message contains explicit negation/withdrawal AFTER the quote
                tail_start = sales_quote_verified.char_end or 0
                tail = m.text[tail_start:]
                if _SALES_WITHDRAWAL_RE.search(tail):
                    decision.drop_sales_lead = True
                    decision.contradictions.append("sales_interest_withdrawn")
                    decision.evidence_items.append(
                        EvidenceItem(
                            msg_id=m.id,
                            speaker="customer",
                            exact_quote=tail.strip()[:160],
                            referenced_field="sales_lead",
                            stance="contradicting",
                            rule_id="SLOTGUARD_SALES_WITHDRAWN",
                        )
                    )
                    break
            elif seen_quote_turn and _SALES_WITHDRAWAL_RE.search(m.text):
                decision.drop_sales_lead = True
                decision.contradictions.append("sales_interest_withdrawn")
                decision.evidence_items.append(
                    EvidenceItem(
                        msg_id=m.id,
                        speaker="customer",
                        exact_quote=m.text[:160],
                        referenced_field="sales_lead",
                        stance="contradicting",
                        rule_id="SLOTGUARD_SALES_WITHDRAWN",
                    )
                )
                break

    return decision

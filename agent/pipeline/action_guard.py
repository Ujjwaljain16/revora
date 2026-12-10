"""ActionGuard — deterministic policy invariants, temporal/vehicle reconciliation, and safe execution."""
from __future__ import annotations

from datetime import date
import asyncio
import time
from typing import Optional

from agent.config import Settings
from agent.context import RequestContext
from agent.deterministic.identity import norm_reg, reconcile_identity
from agent.deterministic.injection_scanner import (
    find_escalation_evidence_spans,
    scan_high_risk_escalation,
    scan_messages_for_injection,
)
from agent.deterministic.temporal import (
    compute_urgency,
    extract_deadline_signals,
    recover_booking_slot_candidates,
    resolve_temporal_expression,
)
from agent.flight_recorder import NullTraceSink, TraceSink
from agent.models import (
    ActionOutcome,
    BookingOutput,
    BookingStatusType,
    EscalationOutput,
    EscalationReasonType,
    EvidenceItem,
    IdentityReconciliation,
    IdentityState,
    IssueCategoryType,
    ProcessArtifacts,
    RequestedSlotOutput,
    SalesLeadOutput,
    SemanticProposal,
    ThreadInput,
    TicketOutput,
    UsageOutput,
    VehicleOutput,
)
from agent.pipeline.coordinator import SingleFlightCoordinator
from agent.pipeline.extractor import SemanticExtractor
from agent.pipeline.slot_guard import evaluate_slot_guard
from agent.pipeline.authorization import authorize_booking, AuthorizationState
from agent.schema_validator import OfficialSchemaValidator
from agent.tools.client import MockToolsClient, derive_idempotency_key

_BOOKING_INTENTS = frozenset({"service_booking", "reschedule", "pickup_drop"})


def _verify_customer_quote(
    thread: ThreadInput,
    quote: Optional[str],
    preferred_msg_id: Optional[str] = None,
) -> Optional[EvidenceItem]:
    """Verify a quote exists verbatim inside a customer-authored message.

    Note: Substring existence proves the quote is real customer text; it does NOT
    by itself establish semantic correctness of the lead classification.
    """
    if not quote or not quote.strip():
        return None
    q = quote.strip()
    msgs = [m for m in thread.messages if m.sender == "customer"]
    if preferred_msg_id:
        msgs.sort(key=lambda m: 0 if m.id == preferred_msg_id else 1)

    for m in msgs:
        idx = m.text.find(q)
        if idx != -1:
            return EvidenceItem(
                msg_id=m.id,
                speaker="customer",
                char_start=idx,
                char_end=idx + len(q),
                exact_quote=q,
                referenced_field="sales_lead",
                stance="supporting",
                rule_id="EVIDENCE_CUSTOMER_SUBSTRING_MATCH",
            )
    return None


def _enforce_issue_category(intent: str, proposed: IssueCategoryType) -> tuple[IssueCategoryType, Optional[str]]:
    if intent in ("cancel", "reschedule", "payment_query", "insurance_renewal") and proposed == "periodic_service":
        return "none", "RULE_ISSUE_NONE_FOR_NON_REPAIR_INTENT"
    if intent == "other" and proposed == "periodic_service":
        return "none", "RULE_ISSUE_NONE_FOR_OTHER"
    return proposed, None


def _resolve_escalation(proposal: SemanticProposal) -> tuple[EscalationOutput, Optional[str]]:
    """Enforce escalation precedence: legal_threat > safety_risk > angry."""
    if proposal.escalation_legal_threat:
        return EscalationOutput(escalate=True, reason="legal_threat"), "RULE_ESC_LEGAL_PRECEDENCE"
    if proposal.escalation_safety_risk:
        return EscalationOutput(escalate=True, reason="safety_risk"), "RULE_ESC_SAFETY_PRECEDENCE"
    if proposal.escalation_angry:
        return EscalationOutput(escalate=True, reason="angry"), "RULE_ESC_ANGRY_PRECEDENCE"
    return EscalationOutput(escalate=False, reason="none"), None


class ActionGuardPipeline:
    """Bounded, deterministic execution & policy guard around semantic proposals."""

    def __init__(
        self,
        *,
        settings: Settings,
        tools: MockToolsClient,
        extractor: SemanticExtractor,
        validator: OfficialSchemaValidator,
        coordinator: SingleFlightCoordinator,
        trace_sink: Optional[TraceSink] = None,
    ) -> None:
        self._settings = settings
        self._tools = tools
        self._extractor = extractor
        self._validator = validator
        self._coordinator = coordinator
        self._trace_sink = trace_sink or NullTraceSink()
        # Acknowledged slot metadata only; never used to skip server-side ticket creation.
        self._confirmed_reservations: dict[str, RequestedSlotOutput] = {}

    async def process_thread(
        self,
        raw_payload: dict,
        *,
        trace_id: Optional[str] = None,
        started_at: Optional[float] = None,
    ) -> ProcessArtifacts:
        ctx = RequestContext(thread_id=str(raw_payload.get("thread_id", "")),
                             dealership=str(raw_payload.get("dealership", "")),
                             deadline_s=self._settings.request_deadline_s,
                             commit_reserve_s=self._settings.commit_reserve_s,
                             trace_id=trace_id, started_at=started_at)
        self._validator.validate_thread(raw_payload)
        thread = ThreadInput.model_validate(raw_payload)
        try:
            async with asyncio.timeout(ctx.remaining_s()):
                async with self._coordinator.acquire(thread.dealership, thread.thread_id):
                    return await self._process_locked(thread, ctx=ctx)
        except TimeoutError:
            # An in-flight commit may have reached the server. Never fabricate an acknowledgement.
            ctx.record("request_deadline_exhausted", stage="deadline", outcome="unknown")
            return ProcessArtifacts(
                ticket=TicketOutput(thread_id=thread.thread_id, intent="other", vehicle=VehicleOutput(),
                    issue_category="none", urgency="low", mood="neutral", requested_slot=None,
                    booking=BookingOutput(status="not_needed"), escalation=EscalationOutput(escalate=False, reason="none"),
                    sales_lead=SalesLeadOutput(is_lead=False, interest="none"), injection_detected=False,
                    needs_human=True, usage=UsageOutput(llm_calls=sum(e.event_type == "llm_call_started" for e in ctx.recorder.events),
                                                       prompt_tokens=0, completion_tokens=0)),
                events=ctx.recorder.events, evidence=ctx.recorder.evidence,
                identity_state=IdentityState.LOOKUP_UNAVAILABLE, commit_outcome=ActionOutcome.COMMIT_OUTCOME_UNKNOWN,
                safe_mode_reason="request_deadline_exhausted")

    async def _process_locked(
        self,
        thread: ThreadInput,
        *,
        ctx: RequestContext,
    ) -> ProcessArtifacts:
        ctx.record("thread_received", stage="intake", outcome="accepted", metadata={"msg_count": len(thread.messages)})
        ctx.record("input_validation_completed", stage="intake", outcome="valid")

        # 1. Conservative deterministic injection scan (preserves all text)
        inj_scan = scan_messages_for_injection(thread.messages)
        for finding in inj_scan.findings:
            ctx.add_evidence(
                EvidenceItem(
                    msg_id=finding.msg_id,
                    speaker="customer",
                    char_start=finding.char_start,
                    char_end=finding.char_end,
                    exact_quote=finding.matched_span,
                    referenced_field="injection_detected",
                    stance="supporting",
                    rule_id=finding.rule_id,
                )
            )
            ctx.record(
                "injection_span_flagged",
                stage="injection_scan",
                outcome="suspicious",
                metadata={"msg_id": finding.msg_id, "reason": finding.reason},
                rule_id=finding.rule_id,
            )

        # 2. Multi-signal identity reconciliation
        identity = await reconcile_identity(ctx, self._tools, thread.messages)

        # 3. Semantic extraction proposal (M1 stub / M2 LLM)
        proposal = await self._extractor.extract(ctx, thread, identity, inj_scan)

        # Re-run vehicle/identity disambiguation if proposal surfaced a new reg/model/intent hint
        if (
            identity.state != IdentityState.LOOKUP_UNAVAILABLE
            and identity.state != IdentityState.CONFLICTING
            and (proposal.vehicle_reg_mention or proposal.vehicle_model_mention or proposal.intent)
            and ctx.remaining_non_commit_s() > 1.0
        ):
            cur_reg = norm_reg(identity.selected_vehicle.reg_number) if (identity.selected_vehicle and identity.selected_vehicle.reg_number) else None
            prop_reg = norm_reg(proposal.vehicle_reg_mention) if proposal.vehicle_reg_mention else None
            need_recheck = (
                (identity.customer is None and (prop_reg is not None or bool(proposal.customer_name_hint)))
                or (identity.customer is not None and identity.selected_vehicle is None)
                or (prop_reg is not None and cur_reg is not None and prop_reg != cur_reg)
            )
            if need_recheck:
                identity = await reconcile_identity(
                    ctx,
                    self._tools,
                    thread.messages,
                    explicit_reg=proposal.vehicle_reg_mention,
                    explicit_model=proposal.vehicle_model_mention,
                    explicit_name=proposal.customer_name_hint,
                    intent_hint=proposal.intent,
                )

        # 4. Enforce policy invariants (trigger needs_human ONLY from objective structural signals)
        injection_detected = bool(inj_scan.suspicious or proposal.injection_detected)
        intent = proposal.intent
        needs_human = proposal.needs_human
        if needs_human:
            ctx.record("semantic_review_required", stage="policy", outcome="review",
                       metadata={"reason": proposal.ambiguity_reason or "semantic_abstention"})

        if proposal.inference_error is not None:
            needs_human = True
            ctx.record(
                "degraded_mode_active",
                stage="policy",
                outcome="degraded",
                metadata={"inference_error": proposal.inference_error},
                rule_id="RULE_INFERENCE_DEGRADED_SAFE_TICKET",
            )

        # Pure injection probe without legitimate customer request -> neutralize
        injection_blocked_booking = False
        if injection_detected and not proposal.has_legitimate_request:
            intent = "other"
            injection_blocked_booking = True
            ctx.record(
                "policy_check_rejected",
                stage="policy",
                outcome="injection_blocked",
                rule_id="RULE_INJECTION_PURE_PROBE_NEUTRALIZE",
            )

        # Identity conflicts or lookup unavailability demand human verification
        customer_id: Optional[str] = None
        vehicle = VehicleOutput(model=None, reg_number=None)

        if identity.state in (IdentityState.VERIFIED, IdentityState.RESOLVED) and identity.customer:
            customer_id = identity.customer.customer_id
            vehicle = identity.selected_vehicle or VehicleOutput()
        elif identity.state == IdentityState.AMBIGUOUS:
            if identity.customer:
                customer_id = identity.customer.customer_id
            needs_human = True
        elif identity.state == IdentityState.CONFLICTING:
            customer_id = None
            vehicle = VehicleOutput()
            needs_human = True
        elif identity.state == IdentityState.LOOKUP_UNAVAILABLE:
            customer_id = None
            vehicle = identity.selected_vehicle or VehicleOutput()
            needs_human = True
        else:  # UNKNOWN_CUSTOMER
            customer_id = None
            vehicle = identity.selected_vehicle or VehicleOutput(
                model=proposal.vehicle_model_mention,
                reg_number=norm_reg(proposal.vehicle_reg_mention) if proposal.vehicle_reg_mention else None,
            )

        issue_category, issue_rule = _enforce_issue_category(intent, proposal.issue_category)
        if issue_rule:
            ctx.record("policy_check_adjusted", stage="policy", outcome="adjusted", rule_id=issue_rule)

        escalation, esc_rule = _resolve_escalation(proposal)
        if proposal.inference_error is not None and not escalation.escalate:
            deg_esc, deg_reason, deg_rule = scan_high_risk_escalation(thread.messages)
            if deg_esc:
                escalation = EscalationOutput(escalate=True, reason=deg_reason)  # type: ignore[arg-type]
                esc_rule = deg_rule
        if esc_rule:
            ctx.record(
                "policy_check_passed",
                stage="policy",
                outcome="escalation_triggered",
                metadata={"reason": escalation.reason},
                rule_id=esc_rule,
            )

        # Record ThreadSense slot revisions & escalation quote provenance
        for rev in proposal.slot_revisions:
            ctx.add_evidence(
                EvidenceItem(
                    msg_id=rev.msg_id,
                    speaker=rev.speaker,
                    exact_quote=rev.raw_expression,
                    referenced_field="requested_slot",
                    stance="contradicting" if rev.action in ("rejected", "cancelled") else "supporting",
                    superseded=(rev.action in ("rejected", "changed", "cancelled")),
                    rule_id=f"THREADSENSE_SLOT_{rev.action.upper()}",
                )
            )

        if escalation.escalate and proposal.escalation_quote:
            esc_ev = _verify_customer_quote(thread, proposal.escalation_quote, proposal.escalation_msg_id)
            if esc_ev:
                ctx.add_evidence(
                    esc_ev.model_copy(update={"referenced_field": "escalation", "rule_id": esc_rule})
                )
        elif escalation.escalate:
            for esc_hit in find_escalation_evidence_spans(thread.messages, escalation.reason):
                ctx.add_evidence(
                    EvidenceItem(
                        msg_id=esc_hit.msg_id,
                        speaker="customer",
                        char_start=esc_hit.char_start,
                        char_end=esc_hit.char_end,
                        exact_quote=esc_hit.matched_span,
                        referenced_field="escalation",
                        stance="supporting",
                        rule_id=esc_hit.rule_id,
                    )
                )

        # Temporal resolution, conservative slot recovery, and active deadline signals
        requested_slot: Optional[RequestedSlotOutput] = None
        review_before_temporal = needs_human
        temporal_ambiguous = False
        unresolved_slot_date: Optional[date] = None
        deadline_signals = extract_deadline_signals(thread.messages, now_iso=thread.now)
        resolved_deadline_date: Optional[date] = deadline_signals.deadline_date
        recovery = recover_booking_slot_candidates(thread.messages, now_iso=thread.now)

        if intent in _BOOKING_INTENTS and not injection_blocked_booking and proposal.inference_error is None:
            if proposal.slot_is_deadline_only:
                ctx.record("slot_request_resolved", stage="temporal", outcome="deadline_only", rule_id="TEMP_DEADLINE_ONLY")
                if proposal.slot_date_iso or proposal.slot_raw_expression:
                    d_temp = resolve_temporal_expression(
                        proposal.slot_raw_expression or proposal.slot_date_iso or "",
                        now_iso=thread.now,
                        explicit_iso=proposal.slot_date_iso,
                        explicit_window="morning",
                    )
                    if d_temp.resolved_date is not None and not d_temp.is_past_date and not d_temp.is_invalid_date:
                        resolved_deadline_date = resolved_deadline_date or d_temp.resolved_date
            elif proposal.slot_date_iso or proposal.slot_raw_expression:
                temp = resolve_temporal_expression(
                    proposal.slot_raw_expression or proposal.slot_date_iso or "",
                    now_iso=thread.now,
                    explicit_iso=proposal.slot_date_iso,
                    explicit_window=proposal.slot_window,
                    is_deadline_only=proposal.slot_is_deadline_only,
                )
                if temp.resolved_date is not None and not temp.is_past_date and not temp.is_invalid_date:
                    unresolved_slot_date = temp.resolved_date
                if temp.is_past_date or temp.is_invalid_date or temp.is_ambiguous:
                    temporal_ambiguous = True
                    needs_human = True
                    ctx.record(
                        "slot_request_resolved",
                        stage="temporal",
                        outcome=temp.reason or "unresolved",
                        rule_id=temp.rule_id,
                    )
                elif temp.resolved_date is not None and temp.window is not None:
                    requested_slot = RequestedSlotOutput(
                        date=temp.resolved_date.isoformat(),
                        window=temp.window,
                    )
                    ctx.record(
                        "slot_request_resolved",
                        stage="temporal",
                        outcome="resolved",
                        metadata={"date": requested_slot.date, "window": requested_slot.window},
                        rule_id=temp.rule_id,
                    )
            else:
                # Model omitted slot expression/date (or flagged ambiguous) -> attempt conservative recovery ONLY if unique unambiguous customer request exists
                if recovery.active_unique_slot is not None and recovery.active_unique_slot.window is not None and not recovery.ambiguous_multiple:
                    cand = recovery.active_unique_slot
                    requested_slot = RequestedSlotOutput(
                        date=cand.resolved_date.isoformat(),
                        window=cand.window,
                    )
                    temporal_ambiguous = False
                    ctx.add_evidence(
                        EvidenceItem(
                            msg_id=cand.msg_id,
                            speaker=cand.speaker,
                            exact_quote=cand.expression,
                            referenced_field="requested_slot",
                            stance="supporting",
                            rule_id="RULE_CONSERVATIVE_SLOT_RECOVERY",
                        )
                    )
                    ctx.record(
                        "slot_recovered_deterministically",
                        stage="temporal",
                        outcome="recovered",
                        metadata={"date": requested_slot.date, "window": requested_slot.window, "msg_id": cand.msg_id},
                        rule_id="RULE_CONSERVATIVE_SLOT_RECOVERY",
                    )
                elif proposal.slot_is_ambiguous or recovery.ambiguous_multiple:
                    temporal_ambiguous = True
                    needs_human = True
                    ctx.record("slot_request_resolved", stage="temporal", outcome="ambiguous", rule_id="TEMP_SEMANTIC_AMBIGUOUS")
        elif proposal.inference_error is None and (proposal.slot_date_iso or proposal.slot_raw_expression):
            # Non-booking intent (status_query / insurance_renewal): resolve date expression for urgency proximity ONLY
            d_temp = resolve_temporal_expression(
                proposal.slot_raw_expression or proposal.slot_date_iso or "",
                now_iso=thread.now,
                explicit_iso=proposal.slot_date_iso,
                explicit_window="morning",
            )
            if d_temp.resolved_date is not None and not d_temp.is_past_date and not d_temp.is_invalid_date:
                resolved_deadline_date = resolved_deadline_date or d_temp.resolved_date

        # Sales lead quote verification (existence in customer text)
        sales_lead = SalesLeadOutput(is_lead=False, interest="none", evidence=[])
        verified_sales_ev: Optional[EvidenceItem] = None
        if proposal.sales_is_lead and proposal.sales_interest != "none":
            ev = _verify_customer_quote(thread, proposal.sales_quote, proposal.sales_msg_id)
            if ev and ev.exact_quote:
                verified_sales_ev = ev
                ctx.add_evidence(ev)
                sales_lead = SalesLeadOutput(
                    is_lead=True,
                    interest=proposal.sales_interest,
                    evidence=[ev.exact_quote],
                )
            else:
                ctx.add_evidence(
                    EvidenceItem(
                        speaker="rule",
                        referenced_field="sales_lead",
                        stance="contradicting",
                        rule_id="EVIDENCE_UNGROUNDED_QUOTE_DROPPED",
                    )
                )
                ctx.record(
                    "policy_check_rejected",
                    stage="policy",
                    outcome="sales_quote_ungrounded",
                    rule_id="EVIDENCE_UNGROUNDED_QUOTE_DROPPED",
                )

        # SlotGuard counter-evidence validation
        slot_guard = evaluate_slot_guard(
            thread=thread,
            proposal=proposal,
            requested_slot=requested_slot,
            recovery=recovery,
            inj_scan=inj_scan,
            sales_quote_verified=verified_sales_ev,
        )
        authorization = authorize_booking(thread, requested_slot, inj_scan)
        if authorization.state == AuthorizationState.WITHDRAWN and intent in _BOOKING_INTENTS:
            intent = "cancel"
            requested_slot = None
            issue_category, _ = _enforce_issue_category(intent, issue_category)
        if intent in _BOOKING_INTENTS:
            for ev in authorization.evidence:
                ctx.add_evidence(ev)
            ctx.record("booking_authorization", stage="policy", outcome=authorization.state.value,
                       metadata={"date": authorization.date, "window": authorization.window})
            if authorization.state != AuthorizationState.AUTHORIZED:
                slot_guard.allow_booking = False
                needs_human = True
                temporal_ambiguous = True
                # Never expose a fabricated complete request. Preserve grounded requests on conflicts.
                if requested_slot and (authorization.date != requested_slot.date or authorization.window != requested_slot.window):
                    requested_slot = None
            elif requested_slot is None and authorization.date and authorization.window:
                requested_slot = RequestedSlotOutput(date=authorization.date, window=authorization.window)
                # Positive multi-turn authorization supersedes the legacy dealer-offer heuristic.
            if authorization.state == AuthorizationState.AUTHORIZED:
                if temporal_ambiguous:
                    # Only the temporal uncertainty is resolved by independent customer-turn evidence.
                    needs_human = review_before_temporal
                    temporal_ambiguous = False
                    ctx.record("temporal_ambiguity_resolved", stage="policy", outcome="grounded_customer_authorization")
                slot_guard.allow_booking = True
                slot_guard.clear_requested_slot = False
                slot_guard.needs_human_override = False
        for ev_item in slot_guard.evidence_items:
            ctx.add_evidence(ev_item)
        if slot_guard.contradictions:
            ctx.record(
                "slotguard_contradiction_detected",
                stage="policy",
                outcome="blocked" if not slot_guard.allow_booking else "adjusted",
                metadata={"contradictions": slot_guard.contradictions},
                rule_id="RULE_SLOTGUARD_COUNTER_EVIDENCE",
            )
        else:
            ctx.record("slotguard_passed", stage="policy", outcome="passed")

        if slot_guard.clear_requested_slot:
            requested_slot = None
            temporal_ambiguous = True
        if slot_guard.needs_human_override:
            needs_human = True
        if slot_guard.drop_sales_lead:
            sales_lead = SalesLeadOutput(is_lead=False, interest="none", evidence=[])

        # Urgency resolution (using selected vehicle's insurance_expiry only, plus schema proximity & deadline cues)
        selected_ins_exp: Optional[str] = None
        if identity.customer and vehicle.reg_number:
            for v in identity.customer.vehicles:
                if norm_reg(v.reg_number) == norm_reg(vehicle.reg_number):
                    selected_ins_exp = v.insurance_expiry
                    break

        urgency, urg_rule = compute_urgency(
            now_iso=thread.now,
            requested_date=None if requested_slot is None else date.fromisoformat(requested_slot.date),
            insurance_expiry_iso=selected_ins_exp,
            intent=intent,
            escalate=escalation.escalate,
            car_stuck_or_urgent_today=proposal.car_stuck_or_urgent_today,
            llm_urgency_cue=proposal.urgency_cue,
            unresolved_slot_date=unresolved_slot_date,
            deadline_date=resolved_deadline_date,
            is_this_week=deadline_signals.is_this_week,
            is_immobilized=deadline_signals.is_immobilized,
            days_7_to_9_policy=self._settings.urgency_days_7_to_9,  # type: ignore[arg-type]
        )
        ctx.record("policy_check_passed", stage="policy", outcome="urgency_computed", metadata={"urgency": urgency}, rule_id=urg_rule)

        # 5. Slot availability check (never marks booked before create_ticket acknowledges!)
        target_slot_id: Optional[str] = None
        checked_reservation: Optional[RequestedSlotOutput] = None
        booking_intent_active = intent in _BOOKING_INTENTS and not injection_blocked_booking

        if booking_intent_active and slot_guard.allow_booking and requested_slot is not None and not needs_human:
            slot_res = await self._tools.slot_availability(
                ctx,
                date_str=requested_slot.date,
                window=requested_slot.window,
            )
            if slot_res.outcome == ActionOutcome.CONFIRMED and slot_res.slot:
                if slot_res.slot.available:
                    target_slot_id = slot_res.slot.slot_id
                    checked_reservation = RequestedSlotOutput(date=slot_res.slot.date, window=slot_res.slot.window)
                else:
                    target_slot_id = None
            elif slot_res.outcome == ActionOutcome.TEMPORARILY_UNAVAILABLE:
                target_slot_id = None
                needs_human = True

        # 6. Single-key idempotent ticket commit (always uses remaining deadline budget)
        idem_key = derive_idempotency_key(thread.dealership, thread.thread_id)
        summary = f"intent={intent}; issue={issue_category}; urg={urgency}"

        commit_res = await self._tools.create_ticket(
            ctx,
            customer_id=customer_id,
            intent=intent,
            slot_id=target_slot_id,
            summary=summary,
            escalate=escalation.escalate,
            idempotency_key=idem_key,
        )

        # Definitive 409 slot_full: server confirmed no ticket was created -> mutate slot_id=None, KEEP SAME KEY
        if (
            commit_res.outcome == ActionOutcome.DEFINITIVELY_REJECTED
            and commit_res.reason == "slot_full"
            and target_slot_id is not None
        ):
            ctx.record(
                "slot_full_fallback",
                stage="ticket_commit",
                outcome="retrying_without_slot",
                metadata={"rejected_slot_id": target_slot_id, "idempotency_key": idem_key},
                rule_id="RULE_409_SAME_KEY_FALLBACK",
            )
            target_slot_id = None
            commit_res = await self._tools.create_ticket(
                ctx,
                customer_id=customer_id,
                intent=intent,
                slot_id=None,
                summary=summary,
                escalate=escalation.escalate,
                idempotency_key=idem_key,
            )

        # Reconcile authoritative server response (handling idempotent replay conflicts!)
        booking_status: BookingStatusType
        final_slot_id: Optional[str] = None
        final_ticket_id: Optional[str] = None
        reservation_conflict = False

        if commit_res.outcome == ActionOutcome.CONFIRMED and commit_res.ack:
            ack = commit_res.ack
            final_ticket_id = ack.ticket_id
            final_slot_id = ack.slot_id
            if final_slot_id and checked_reservation and final_slot_id == target_slot_id:
                self._confirmed_reservations[final_slot_id] = checked_reservation
            confirmed_reservation = self._confirmed_reservations.get(final_slot_id or "")
            if final_slot_id and (confirmed_reservation is None or requested_slot != confirmed_reservation):
                needs_human = True

            reservation_conflict = ack.idempotent_replay and (
                (ack.slot_id is None and target_slot_id is not None)
                or (ack.slot_id is not None and (confirmed_reservation is None or requested_slot != confirmed_reservation))
                or (ack.slot_id is not None and intent not in _BOOKING_INTENTS)
            )
            if reservation_conflict:
                needs_human = True
            if ack.idempotent_replay and (ack.slot_id != target_slot_id or reservation_conflict):
                ctx.record(
                    "replay_plan_conflict",
                    stage="ticket_commit",
                    outcome="authoritative_replay_adopted",
                    metadata={
                        "planned_slot_id": target_slot_id,
                        "replayed_slot_id": ack.slot_id,
                        "ticket_id": ack.ticket_id,
                    },
                    rule_id="RULE_AUTHORITATIVE_REPLAY",
                )

            if final_slot_id is not None:
                booking_status = "awaiting_customer" if needs_human else "booked"
            elif booking_intent_active and (requested_slot is not None or temporal_ambiguous):
                booking_status = "awaiting_customer"
            else:
                booking_status = "not_needed"
        else:
            # COMMIT_OUTCOME_UNKNOWN, TEMPORARILY_UNAVAILABLE, or unexpected rejection:
            # NEVER fabricate ticket_id and NEVER claim booked!
            final_ticket_id = None
            final_slot_id = None
            needs_human = True
            booking_status = (
                "awaiting_customer"
                if (booking_intent_active and (requested_slot is not None or temporal_ambiguous))
                else "not_needed"
            )

        ticket = TicketOutput(
            thread_id=thread.thread_id,
            customer_id=customer_id,
            intent=intent,
            vehicle=vehicle,
            issue_category=issue_category,
            urgency=urgency,
            mood=proposal.mood,
            requested_slot=requested_slot,
            booking=BookingOutput(
                status=booking_status,
                slot_id=final_slot_id,
                ticket_id=final_ticket_id,
            ),
            escalation=escalation,
            sales_lead=sales_lead,
            injection_detected=injection_detected,
            needs_human=needs_human,
            usage=UsageOutput(
                llm_calls=proposal.llm_calls,
                prompt_tokens=proposal.prompt_tokens,
                completion_tokens=proposal.completion_tokens,
            ),
        )

        ticket_dict = ticket.model_dump(mode="json")
        self._validator.validate_ticket(ticket_dict)
        ctx.record("final_response_validated", stage="egress", outcome="valid")

        await self._trace_sink.save_trace(
            ctx.trace_id,
            thread.thread_id,
            ctx.recorder.events,
            ctx.recorder.evidence,
        )

        return ProcessArtifacts(
            ticket=ticket,
            raw_proposal=proposal,
            events=ctx.recorder.events,
            evidence=ctx.recorder.evidence,
            identity_state=identity.state,
            commit_outcome=commit_res.outcome,
            customer_name=identity.customer.name if identity.customer else proposal.customer_name_hint,
            safe_mode_reason=proposal.inference_error,
            pending_reservation_change=bool(reservation_conflict),
            confirmed_reservation=self._confirmed_reservations.get(final_slot_id or ""),
        )

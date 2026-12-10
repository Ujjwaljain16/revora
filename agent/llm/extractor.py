"""LLM-backed SemanticExtractor with direct/ThreadSense modes and targeted verification."""
from __future__ import annotations

import re
from typing import Optional

from pydantic import ValidationError

from agent.config import Settings
from agent.context import RequestContext
from agent.deterministic.temporal import recover_booking_slot_candidates
from agent.llm.prompts import (
    CompactDirectSchema,
    CompactDirectV4Schema,
    CompactThreadSenseSchema,
    DirectProposalSchema,
    ThreadSenseProposalSchema,
    VerificationResultSchema,
    build_context_payload,
    build_verification_prompt,
    get_prompt_spec,
)
from agent.llm.providers import ResilientLLMClient
from agent.llm.types import LLMErrorCategory, LLMProviderError, LLMUsage
from agent.models import (
    IdentityReconciliation,
    InjectionScanResult,
    SemanticProposal,
    ThreadInput,
)

_HIGH_RISK_SAFETY_OR_LEGAL_RE = re.compile(
    r"(?:\b(?:consumer\s+court|lawyer|police|fir|legal\s+notice|advocate|"
    r"brake\s+fail|spongy|nearly\s+hit|unsafe\s+to\s+drive|smoke|bonnet\s+se\s+dhuan|"
    r"beech\s+road|band\s+ho\s+gayi)\b|वकील|उपभोक्ता\s+अदालत|एफआईआर|पुलिस|धुआँ|ब्रेक)",
    re.I,
)


def _quote_in_customer_messages(thread: ThreadInput, quote: Optional[str]) -> bool:
    if not quote or not quote.strip():
        return False
    q = quote.strip()
    return any(q in m.text for m in thread.messages if m.sender == "customer")


def _detect_verification_triggers(
    *,
    thread: ThreadInput,
    proposal: SemanticProposal,
    identity: IdentityReconciliation,
) -> list[str]:
    """Objective structural triggers for optional 2nd-pass verification (no confidence floats)."""
    triggers: list[str] = []

    if proposal.sales_is_lead:
        if not _quote_in_customer_messages(thread, proposal.sales_quote):
            triggers.append("sales_quote_missing_in_customer_text")

    if proposal.intent == "cancel" and (proposal.slot_date_iso or proposal.slot_window):
        triggers.append("cancel_intent_with_future_slot")

    cust_joined = " ".join(m.text for m in thread.messages if m.sender == "customer")
    if (
        not (proposal.escalation_legal_threat or proposal.escalation_safety_risk or proposal.escalation_angry)
        and _HIGH_RISK_SAFETY_OR_LEGAL_RE.search(cust_joined)
    ):
        triggers.append("high_risk_safety_or_legal_cue_missed")

    if (
        proposal.intent in ("service_booking", "reschedule", "pickup_drop")
        and not proposal.slot_is_deadline_only
        and proposal.slot_date_iso is None
        and proposal.slot_raw_expression is None
    ):
        rec = recover_booking_slot_candidates(thread.messages, now_iso=thread.now)
        if rec.ambiguous_multiple:
            triggers.append("ambiguous_booking_slot_candidates")

    return triggers


class LLMSemanticExtractor:
    """Implements SemanticExtractor protocol using a configured free-tier LLM provider."""

    def __init__(self, client: ResilientLLMClient, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    def _to_semantic_proposal(
        self,
        parsed: dict,
        *,
        usage: LLMUsage,
    ) -> SemanticProposal:
        strategy = self._settings.prompt_strategy
        if strategy == "direct_v1":
            model_obj = DirectProposalSchema.model_validate(parsed)
        elif strategy == "threadsense_v1":
            model_obj = ThreadSenseProposalSchema.model_validate(parsed)
        elif strategy in ("direct_v2_compact", "direct_v3_compact"):
            model_obj = CompactDirectSchema.model_validate(parsed)
        elif strategy in ("direct_v4_compact", "direct_v5_compact", "direct_v6_compact"):
            model_obj = CompactDirectV4Schema.model_validate(parsed)
        else:
            model_obj = CompactThreadSenseSchema.model_validate(parsed)
        return SemanticProposal(
            **model_obj.model_dump(),
            llm_calls=usage.calls,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            reasoning_tokens=usage.reasoning_tokens,
            usage_available=usage.usage_available,
        )

    async def extract(
        self,
        ctx: RequestContext,
        thread: ThreadInput,
        identity: IdentityReconciliation,
        injection_scan: InjectionScanResult,
    ) -> SemanticProposal:
        sys_prompt, json_schema, prompt_ver = get_prompt_spec(self._settings.prompt_strategy)
        is_compact = self._settings.prompt_strategy.endswith("_compact")
        user_prompt = build_context_payload(
            thread,
            identity,
            injection_scan,
            context_mode=self._settings.context_mode,
            compact=is_compact,
        )

        ctx.record(
            "semantic_extraction_started",
            stage="semantic_extraction",
            outcome="started",
            metadata={"prompt_version": prompt_ver, "context_mode": self._settings.context_mode},
        )

        res, total_usage, err = await self._client.call_json(
            ctx,
            stage="semantic_extraction",
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            json_schema=json_schema,
            reserve_slot_check=True,
        )

        proposal: Optional[SemanticProposal] = None
        validation_failed = False

        if res is not None and res.parsed_json is not None:
            try:
                proposal = self._to_semantic_proposal(res.parsed_json, usage=total_usage)
            except ValidationError as verr:
                validation_failed = True
                ctx.record(
                    "semantic_schema_validation_failed",
                    stage="semantic_extraction",
                    outcome="invalid_output",
                    metadata={"error": str(verr)[:240]},
                )

        # Degraded path if primary inference completely failed (and not repaired below)
        if proposal is None and not validation_failed:
            err_tag = (
                f"{err.category.value}:{err.safe_message}"
                if err is not None
                else "unknown_inference_failure"
            )
            ctx.record(
                "inference_degraded",
                stage="semantic_extraction",
                outcome="degraded",
                metadata={"error": err_tag, "llm_calls": total_usage.calls},
            )
            return SemanticProposal(
                intent="other",
                issue_category="none",
                mood="neutral",
                injection_detected=injection_scan.suspicious,
                has_legitimate_request=True,
                needs_human=True,
                ambiguity_reason=err_tag,
                llm_calls=total_usage.calls,
                prompt_tokens=total_usage.prompt_tokens,
                completion_tokens=total_usage.completion_tokens,
                reasoning_tokens=total_usage.reasoning_tokens,
                usage_available=total_usage.usage_available,
                inference_error=err_tag,
                is_stub=False,
            )

        # Targeted 2nd-pass verification (on schema repair or structural triggers)
        triggers: list[str] = ["invalid_structured_output"] if validation_failed else []
        if proposal is not None and self._settings.enable_targeted_verification:
            triggers.extend(
                _detect_verification_triggers(thread=thread, proposal=proposal, identity=identity)
            )

        if triggers and ctx.remaining_for_llm_s(reserve_for_slot_check_s=self._settings.slot_check_reserve_s) > 4.0:
            ctx.record(
                "targeted_verification_triggered",
                stage="semantic_verification",
                outcome="triggered",
                metadata={"triggers": triggers},
            )
            if validation_failed:
                # Retry full schema extraction once with explicit repair instruction
                repair_sys = sys_prompt + "\nPREVIOUS OUTPUT FAILED SCHEMA VALIDATION. Return strictly valid JSON matching all required fields and enums."
                v_res, v_usage, v_err = await self._client.call_json(
                    ctx,
                    stage="semantic_verification",
                    system_prompt=repair_sys,
                    user_prompt=user_prompt,
                    json_schema=json_schema,
                    reserve_slot_check=True,
                )
                total_usage.add(v_usage)
                if v_res is not None and v_res.parsed_json is not None:
                    try:
                        proposal = self._to_semantic_proposal(v_res.parsed_json, usage=total_usage)
                    except ValidationError:
                        proposal = None
                if proposal is None:
                    err_tag = f"{LLMErrorCategory.INVALID_OUTPUT.value}:schema_validation_failed_after_repair"
                    return SemanticProposal(
                        intent="other",
                        issue_category="none",
                        mood="neutral",
                        injection_detected=injection_scan.suspicious,
                        needs_human=True,
                        ambiguity_reason=err_tag,
                        llm_calls=total_usage.calls,
                        prompt_tokens=total_usage.prompt_tokens,
                        completion_tokens=total_usage.completion_tokens,
                        reasoning_tokens=total_usage.reasoning_tokens,
                        usage_available=total_usage.usage_available,
                        inference_error=err_tag,
                    )
            elif proposal is not None:
                v_sys, v_user, v_schema = build_verification_prompt(
                    thread=thread,
                    identity=identity,
                    injection_scan=injection_scan,
                    primary_proposal=proposal.model_dump(
                        exclude={"llm_calls", "prompt_tokens", "completion_tokens", "reasoning_tokens", "usage_available", "inference_error", "is_stub"}
                    ),
                    trigger_reasons=triggers,
                    context_mode=self._settings.context_mode,
                )
                v_res, v_usage, v_err = await self._client.call_json(
                    ctx,
                    stage="semantic_verification",
                    system_prompt=v_sys,
                    user_prompt=v_user,
                    json_schema=v_schema,
                    reserve_slot_check=True,
                )
                total_usage.add(v_usage)
                if v_res is not None and v_res.parsed_json is not None:
                    try:
                        v_obj = VerificationResultSchema.model_validate(v_res.parsed_json)
                        proposal = proposal.model_copy(
                            update={
                                "intent": v_obj.intent,
                                "escalation_legal_threat": v_obj.escalation_legal_threat,
                                "escalation_safety_risk": v_obj.escalation_safety_risk,
                                "escalation_angry": v_obj.escalation_angry,
                                "escalation_quote": v_obj.escalation_quote,
                                "sales_is_lead": v_obj.sales_is_lead,
                                "sales_interest": v_obj.sales_interest,
                                "sales_quote": v_obj.sales_quote,
                                "sales_msg_id": v_obj.sales_msg_id,
                                "slot_date_iso": v_obj.slot_date_iso,
                                "slot_window": v_obj.slot_window,
                                "slot_is_ambiguous": v_obj.slot_is_ambiguous,
                                "needs_human": proposal.needs_human or v_obj.needs_human,
                            }
                        )
                        ctx.record(
                            "targeted_verification_completed",
                            stage="semantic_verification",
                            outcome="applied",
                            metadata={"triggers": triggers},
                        )
                    except ValidationError:
                        ctx.record(
                            "targeted_verification_failed",
                            stage="semantic_verification",
                            outcome="invalid_verification_output",
                            metadata={"triggers": triggers},
                        )
                else:
                    ctx.record(
                        "targeted_verification_failed",
                        stage="semantic_verification",
                        outcome=v_err.category.value if v_err else "failed",
                        metadata={"triggers": triggers},
                    )

        if proposal is None:
            err_tag = f"{LLMErrorCategory.INVALID_OUTPUT.value}:schema_validation_failed_no_repair_budget"
            return SemanticProposal(
                intent="other",
                issue_category="none",
                mood="neutral",
                injection_detected=injection_scan.suspicious,
                needs_human=True,
                ambiguity_reason=err_tag,
                llm_calls=total_usage.calls,
                prompt_tokens=total_usage.prompt_tokens,
                completion_tokens=total_usage.completion_tokens,
                reasoning_tokens=total_usage.reasoning_tokens,
                usage_available=total_usage.usage_available,
                inference_error=err_tag,
            )

        proposal = proposal.model_copy(
            update={
                "llm_calls": total_usage.calls,
                "prompt_tokens": total_usage.prompt_tokens,
                "completion_tokens": total_usage.completion_tokens,
                "reasoning_tokens": total_usage.reasoning_tokens,
                "usage_available": total_usage.usage_available,
            }
        )
        return proposal

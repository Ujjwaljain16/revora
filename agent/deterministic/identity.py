"""Multi-signal customer identity reconciliation and vehicle disambiguation.

Guarantees:
- Never hardcodes or reads raw mock database files.
- Distinguishes genuine 404 from transient 503/timeout failures.
- Separates customer-level pending_payment_inr from vehicle-level open_job/insurance_expiry.
- Surfaces conflicting identifiers explicitly rather than silently discarding them.
"""
from __future__ import annotations

import asyncio
import re
from typing import Iterable, Optional

from agent.context import RequestContext
from agent.deterministic.plate_normalizer import extract_plate_candidates
from agent.models import (
    ActionOutcome,
    CustomerRecord,
    CustomerVehicleRecord,
    EvidenceItem,
    IdentityReconciliation,
    IdentityState,
    MessageInput,
    PlateCandidate,
    VehicleOutput,
)
from agent.tools.client import MockToolsClient

_MODEL_KEYWORDS: dict[str, str] = {
    "city": "Honda City",
    "creta": "Hyundai Creta",
    "venue": "Hyundai Venue",
    "verna": "Hyundai Verna",
    "i20": "Hyundai i20",
    "seltos": "Kia Seltos",
    "sonet": "Kia Sonet",
    "hector": "MG Hector",
    "scorpio": "Mahindra Scorpio-N",
    "scorpio-n": "Mahindra Scorpio-N",
    "xuv700": "Mahindra XUV700",
    "xuv 700": "Mahindra XUV700",
    "baleno": "Maruti Baleno",
    "brezza": "Maruti Brezza",
    "dzire": "Maruti Dzire",
    "swift": "Maruti Swift",
    "nexon": "Tata Nexon",
    "punch": "Tata Punch",
    "glanza": "Toyota Glanza",
    "innova": "Toyota Innova Crysta",
    "crysta": "Toyota Innova Crysta",
}

_NAME_HINT_PATTERNS = [
    re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+here\b"),
    re.compile(r"\bthis\s+is\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b", re.I),
    re.compile(r"\bname['’]?s\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b", re.I),
    re.compile(r"\bmain\s+([A-Z][a-z]+)\s+bol\s+rah[ai]\b", re.I),
    re.compile(r"(?:^|\s)-\s*([A-Z][a-z]{2,})\b"),
    re.compile(r"\b(?:Mr\.|Ms\.|Mrs\.)\s+([A-Z][a-z]+)\b"),
]

_NON_NAME_WORDS = frozenset(
    {
        "hi", "hello", "sir", "madam", "maam", "sharma", "motors", "service",
        "creta", "swift", "baleno", "dzire", "nexon", "punch", "seltos", "sonet",
        "verna", "hector", "glanza", "innova", "scorpio", "brezza", "city", "venue",
    }
)


def norm_phone(phone: str) -> str:
    cleaned = re.sub(r"[\s\-]", "", phone.strip())
    return cleaned if cleaned.startswith("+") else f"+{cleaned}"


def norm_reg(reg: str) -> str:
    return re.sub(r"[\s\-]", "", reg.strip()).upper()


def extract_model_mentions(messages: Iterable[MessageInput]) -> list[tuple[str, str]]:
    """Return list of (canonical_model, msg_id) mentioned in messages."""
    hits: list[tuple[str, str]] = []
    seen: set[str] = set()
    for msg in messages:
        low = msg.text.lower()
        for kw, canonical in _MODEL_KEYWORDS.items():
            if re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", low):
                if canonical not in seen:
                    seen.add(canonical)
                    hits.append((canonical, msg.id))
    return hits


def extract_name_hints(messages: Iterable[MessageInput]) -> list[str]:
    hints: list[str] = []
    seen: set[str] = set()
    greeting_prefix = re.compile(r"^(?:hi|hello|hey|dear|sir|madam|ma'am|maam)\s+", re.I)
    for msg in messages:
        for pat in _NAME_HINT_PATTERNS:
            for m in pat.finditer(msg.text):
                cand = greeting_prefix.sub("", m.group(1).strip()).strip()
                if cand.lower() in _NON_NAME_WORDS or len(cand) < 3:
                    continue
                if cand.lower() not in seen:
                    seen.add(cand.lower())
                    hints.append(cand)
    return hints


def _pick_vehicle_for_customer(
    customer: CustomerRecord,
    *,
    plate_candidates: list[PlateCandidate],
    model_mentions: list[tuple[str, str]],
    explicit_reg: Optional[str],
    explicit_model: Optional[str],
    intent_hint: Optional[str],
) -> tuple[Optional[VehicleOutput], Optional[str], list[str]]:
    """Resolve which vehicle of a confirmed customer is the thread subject.

    Returns (VehicleOutput_or_None, rule_id, conflicts).
    """
    vehicles = customer.vehicles
    if not vehicles:
        return None, None, []

    reg_targets = [norm_reg(p.reg_number) for p in plate_candidates]
    if explicit_reg:
        reg_targets.insert(0, norm_reg(explicit_reg))

    # 1. Exact reg match in customer garage
    matched_by_reg: list[CustomerVehicleRecord] = []
    for target in reg_targets:
        for v in vehicles:
            if norm_reg(v.reg_number) == target and v not in matched_by_reg:
                matched_by_reg.append(v)

    if len(matched_by_reg) == 1:
        v = matched_by_reg[0]
        return VehicleOutput(model=v.model, reg_number=norm_reg(v.reg_number)), "VEH_MATCH_REG", []
    if len(matched_by_reg) > 1:
        return None, "VEH_AMBIGUOUS_MULTI_REG", []

    # 2. Model match in customer garage (prioritize LLM's resolved explicit_model before regex hints)
    if explicit_model:
        em_low = explicit_model.strip().lower()
        em_canon = _MODEL_KEYWORDS.get(em_low, em_low).lower()
        explicit_matches = [
            v
            for v in vehicles
            if v.model.lower() == em_canon
            or em_low in v.model.lower()
            or em_canon in v.model.lower()
        ]
        if len(explicit_matches) == 1:
            v = explicit_matches[0]
            return VehicleOutput(model=v.model, reg_number=norm_reg(v.reg_number)), "VEH_MATCH_EXPLICIT_MODEL", []

    model_targets = [m for m, _ in model_mentions]
    matched_by_model: list[CustomerVehicleRecord] = []
    for mt in model_targets:
        for v in vehicles:
            if v.model.lower() == mt.lower() and v not in matched_by_model:
                matched_by_model.append(v)

    if len(matched_by_model) == 1:
        v = matched_by_model[0]
        return VehicleOutput(model=v.model, reg_number=norm_reg(v.reg_number)), "VEH_MATCH_MODEL", []

    # 3. Single vehicle in garage
    if len(vehicles) == 1:
        v = vehicles[0]
        # Check if customer explicitly mentioned a completely different car model
        if model_targets and all(mt.lower() != v.model.lower() for mt in model_targets):
            return (
                None,
                "VEH_MODEL_CONFLICT",
                [f"Thread mentions {model_targets[0]}, but customer owns {v.model}"],
            )
        return VehicleOutput(model=v.model, reg_number=norm_reg(v.reg_number)), "VEH_SINGLE_GARAGE", []

    # 4. Multi-vehicle disambiguation via vehicle-level open_job (NOT customer pending_payment_inr!)
    if intent_hint in ("status_query", "complaint"):
        open_job_vehs = [v for v in vehicles if v.open_job]
        if len(open_job_vehs) == 1:
            v = open_job_vehs[0]
            return VehicleOutput(model=v.model, reg_number=norm_reg(v.reg_number)), "VEH_MATCH_OPEN_JOB", []

    return None, "VEH_AMBIGUOUS_MULTI_VEHICLE", []


def ground_identity_hints(messages, explicit_reg=None, explicit_model=None, explicit_name=None):
    """Model hints may select only identifiers actually supplied by the customer."""
    customer = [m for m in messages if m.sender == "customer"]
    regs = {norm_reg(p.reg_number) for p in extract_plate_candidates(customer)}
    models = {model.casefold() for model, _ in extract_model_mentions(customer)}
    literal = "\n".join(m.text for m in customer).casefold()
    reg = explicit_reg if explicit_reg and norm_reg(explicit_reg) in regs else None
    model = explicit_model if explicit_model and (explicit_model.casefold() in models or
        re.search(r"(?<!\w)" + re.escape(explicit_model.casefold()) + r"(?!\w)", literal)) else None
    name = explicit_name if explicit_name and re.search(r"(?<!\w)" + re.escape(explicit_name.casefold()) + r"(?!\w)", literal) else None
    return reg, model, name


async def reconcile_identity(
    ctx: RequestContext,
    tools: MockToolsClient,
    messages: list[MessageInput],
    *,
    explicit_reg: Optional[str] = None,
    explicit_model: Optional[str] = None,
    explicit_name: Optional[str] = None,
    intent_hint: Optional[str] = None,
) -> IdentityReconciliation:
    """Reconcile customer identity across phones, plates, models, and name hints."""
    messages = [m for m in messages if m.sender == "customer"]
    explicit_reg, explicit_model, explicit_name = ground_identity_hints(messages, explicit_reg, explicit_model, explicit_name)
    phones = list(dict.fromkeys(norm_phone(m.phone) for m in messages if m.sender == "customer"))
    plate_candidates = extract_plate_candidates(messages)
    model_mentions = extract_model_mentions(messages)
    name_hints = extract_name_hints(messages)
    if explicit_name and explicit_name.strip() and explicit_name.strip().lower() not in {n.lower() for n in name_hints}:
        name_hints.insert(0, explicit_name.strip())

    ctx.record(
        "identity_candidates_extracted",
        stage="identity_lookup",
        outcome="extracted",
        metadata={
            "phone_count": len(phones),
            "plate_candidates": [p.reg_number for p in plate_candidates],
            "model_mentions": [m for m, _ in model_mentions],
            "name_hints_count": len(name_hints),
        },
    )
    for pc in plate_candidates:
        ctx.record(
            "spoken_registration_normalized",
            stage="identity_lookup",
            outcome="candidate",
            metadata={"reg_number": pc.reg_number, "msg_id": pc.msg_id, "confidence": pc.confidence},
            rule_id=pc.rule_id,
        )

    phone_records: dict[str, CustomerRecord] = {}
    reg_records: dict[str, CustomerRecord] = {}
    name_records: dict[str, CustomerRecord] = {}
    transient_failure = False
    evidence: list[EvidenceItem] = []

    # 1. Lookup all unique customer phones (bounded parallel when >1 phone)
    phone_targets = phones[:3]
    phone_results = (
        await asyncio.gather(*(tools.customer_lookup(ctx, phone=p) for p in phone_targets))
        if phone_targets
        else []
    )
    for res in phone_results:
        if res.outcome == ActionOutcome.TEMPORARILY_UNAVAILABLE:
            transient_failure = True
        elif res.outcome == ActionOutcome.CONFIRMED and res.customer:
            phone_records[res.customer.customer_id] = res.customer
            evidence.append(
                EvidenceItem(
                    speaker="tool",
                    referenced_field="customer_id",
                    stance="supporting",
                    tool_ref=f"customer_lookup:phone:{res.customer.customer_id}",
                )
            )

    # 2. Lookup distinct registration candidates (bounded parallel, including spoken plates)
    unique_regs: list[str] = []
    if explicit_reg:
        unique_regs.append(norm_reg(explicit_reg))
    for pc in plate_candidates:
        if pc.reg_number not in unique_regs:
            unique_regs.append(pc.reg_number)

    reg_targets = unique_regs[:4]
    if len(phones) > len(phone_targets) or len(unique_regs) > len(reg_targets):
        # Bounded lookup work must never turn ignored strong identifiers into
        # apparent certainty. Preserve the resource bound and require clarification.
        transient_failure = True
        ctx.record("identity_signals_unresolved", stage="identity_lookup", outcome="lookup_bound_exceeded")
    reg_results = (
        await asyncio.gather(*(tools.customer_lookup(ctx, reg_number=r) for r in reg_targets))
        if reg_targets
        else []
    )
    for r, res in zip(reg_targets, reg_results):
        if res.outcome == ActionOutcome.TEMPORARILY_UNAVAILABLE:
            transient_failure = True
        elif res.outcome == ActionOutcome.CONFIRMED and res.customer:
            reg_records[res.customer.customer_id] = res.customer
            evidence.append(
                EvidenceItem(
                    speaker="tool",
                    referenced_field="customer_id",
                    stance="supporting",
                    tool_ref=f"customer_lookup:reg:{r}->{res.customer.customer_id}",
                )
            )

    # 3. Lookup by name only if neither phone nor reg uniquely identified a customer
    if not phone_records and not reg_records and name_hints:
        for nh in name_hints[:2]:
            res = await tools.customer_lookup(ctx, name=nh)
            if res.outcome == ActionOutcome.TEMPORARILY_UNAVAILABLE:
                transient_failure = True
            elif res.outcome == ActionOutcome.CONFIRMED:
                for cust in res.matches:
                    name_records[cust.customer_id] = cust

    # --- Reconciliation State Machine ---
    all_records: dict[str, CustomerRecord] = {**phone_records, **reg_records, **name_records}
    phone_cids = set(phone_records.keys())
    reg_cids = set(reg_records.keys())

    # Conflict: multiple distinct customers from phones or strong phone vs reg disagreement
    if len(phone_cids) > 1 or len(reg_cids) > 1 or (phone_cids and reg_cids and phone_cids != reg_cids):
        conflict_msg = f"Strong identifier conflict: phones={sorted(phone_cids)}, regs={sorted(reg_cids)}"
        ctx.record(
            "identity_conflicting",
            stage="identity_reconciliation",
            outcome=IdentityState.CONFLICTING.value,
            metadata={"phone_cids": sorted(phone_cids), "reg_cids": sorted(reg_cids)},
        )
        return IdentityReconciliation(
            state=IdentityState.CONFLICTING,
            customer=None,
            selected_vehicle=None,
            candidate_customers=sorted(all_records.keys()),
            conflicts=[conflict_msg],
            evidence=evidence,
            lookup_had_transient_failure=transient_failure,
        )

    matched_customer: Optional[CustomerRecord] = None
    id_state: IdentityState = IdentityState.UNKNOWN_CUSTOMER

    if phone_cids and reg_cids and phone_cids == reg_cids:
        cid = next(iter(phone_cids))
        matched_customer = all_records[cid]
        id_state = IdentityState.VERIFIED
    elif len(phone_cids) == 1:
        cid = next(iter(phone_cids))
        matched_customer = all_records[cid]
        # Upgrade to VERIFIED if model mention matches a vehicle in their garage
        if any(
            v.model.lower() == m.lower()
            for m, _ in model_mentions
            for v in matched_customer.vehicles
        ):
            id_state = IdentityState.VERIFIED
        else:
            id_state = IdentityState.RESOLVED
    elif len(reg_cids) == 1:
        cid = next(iter(reg_cids))
        matched_customer = all_records[cid]
        id_state = IdentityState.RESOLVED
    elif name_records:
        # Filter name matches by vehicle model/plate if mentioned
        narrowed = list(name_records.values())
        if model_mentions:
            model_set = {m.lower() for m, _ in model_mentions}
            model_filtered = [
                c for c in narrowed if any(v.model.lower() in model_set for v in c.vehicles)
            ]
            if model_filtered:
                narrowed = model_filtered
        if len(narrowed) == 1:
            matched_customer = narrowed[0]
            id_state = IdentityState.RESOLVED
        else:
            ctx.record(
                "identity_ambiguous",
                stage="identity_reconciliation",
                outcome=IdentityState.AMBIGUOUS.value,
                metadata={"candidate_cids": [c.customer_id for c in narrowed]},
            )
            return IdentityReconciliation(
                state=IdentityState.AMBIGUOUS,
                customer=None,
                selected_vehicle=None,
                candidate_customers=[c.customer_id for c in narrowed],
                evidence=evidence,
                lookup_had_transient_failure=transient_failure,
            )
    else:
        # No match found: distinguish transient failure vs genuine 404 unknown customer
        if transient_failure:
            ctx.record(
                "identity_lookup_unavailable",
                stage="identity_reconciliation",
                outcome=IdentityState.LOOKUP_UNAVAILABLE.value,
            )
            return IdentityReconciliation(
                state=IdentityState.LOOKUP_UNAVAILABLE,
                customer=None,
                selected_vehicle=VehicleOutput(
                    model=explicit_model or (model_mentions[0][0] if model_mentions else None),
                    reg_number=norm_reg(explicit_reg)
                    if explicit_reg
                    else (
                        plate_candidates[0].reg_number
                        if plate_candidates and plate_candidates[0].confidence == "high"
                        else None
                    ),
                ),
                evidence=evidence,
                lookup_had_transient_failure=True,
            )
        # Genuinely unknown customer (404): retain valid text-extracted vehicle info
        text_model = explicit_model or (model_mentions[0][0] if model_mentions else None)
        text_reg = norm_reg(explicit_reg) if explicit_reg else (
            plate_candidates[0].reg_number
            if plate_candidates and plate_candidates[0].confidence == "high"
            else None
        )
        ctx.record(
            "identity_unknown_customer",
            stage="identity_reconciliation",
            outcome=IdentityState.UNKNOWN_CUSTOMER.value,
            metadata={"text_model": text_model, "text_reg": text_reg},
        )
        return IdentityReconciliation(
            state=IdentityState.UNKNOWN_CUSTOMER,
            customer=None,
            selected_vehicle=VehicleOutput(model=text_model, reg_number=text_reg),
            evidence=evidence,
            lookup_had_transient_failure=False,
        )

    # Disambiguate vehicle for verified/resolved customer
    veh, veh_rule, veh_conflicts = _pick_vehicle_for_customer(
        matched_customer,
        plate_candidates=plate_candidates,
        model_mentions=model_mentions,
        explicit_reg=explicit_reg,
        explicit_model=explicit_model,
        intent_hint=intent_hint,
    )
    if veh_conflicts:
        ctx.record(
            "identity_conflicting",
            stage="identity_reconciliation",
            outcome=IdentityState.CONFLICTING.value,
            metadata={"conflicts": veh_conflicts, "customer_id": matched_customer.customer_id},
            rule_id=veh_rule,
        )
        return IdentityReconciliation(
            state=IdentityState.CONFLICTING,
            customer=None,
            selected_vehicle=None,
            candidate_customers=[matched_customer.customer_id],
            conflicts=veh_conflicts,
            evidence=evidence,
            lookup_had_transient_failure=transient_failure,
        )

    if veh is None and len(matched_customer.vehicles) > 1:
        id_state = IdentityState.AMBIGUOUS

    ctx.record(
        "identity_resolved",
        stage="identity_reconciliation",
        outcome=id_state.value,
        metadata={
            "customer_id": matched_customer.customer_id,
            "vehicle_reg": veh.reg_number if veh else None,
        },
        rule_id=veh_rule,
    )
    return IdentityReconciliation(
        state=id_state,
        customer=matched_customer,
        selected_vehicle=veh,
        candidate_customers=[matched_customer.customer_id],
        evidence=evidence,
        lookup_had_transient_failure=transient_failure,
    )

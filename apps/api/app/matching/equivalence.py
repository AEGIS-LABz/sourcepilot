"""Hybrid Product Identity & Hard-Rule Equivalence Engine.

Hard technical mismatches (pin count, voltage, model family, pack-size confusion)
always override text similarity and immediately classify offers as INCOMPATIBLE.
"""

import re
from typing import Any, Dict, List

from app.schemas import (
    AttributeCheck,
    MatchStatus,
    NormalizedOffer,
    ProductMatchResult,
    RequirementSpec,
)


# Regexes for deterministic attribute extraction from product titles & descriptions
PIN_RE = re.compile(r"\b(\d{1,3})\s*[-\s]?pins?\b", re.IGNORECASE)
VOLT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*v(?:dc)?\b", re.IGNORECASE)
AMP_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*a(?:mp)?\b", re.IGNORECASE)
WATT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*w(?:att)?\b", re.IGNORECASE)
PACK_RE = re.compile(
    r"\b(?:pack\s*of|set\s*of|combo\s*of|pcs\s*x|x|qty\s*:?)\s*(\d+)\b|\b(\d+)\s*(?:pcs|pieces|nos|units)\b",
    re.IGNORECASE,
)
OHM_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(k|m)?\s*(?:ohm|ω|Ω)\b", re.IGNORECASE)

# Incompatible model family tokens that look visually similar in embeddings
FAMILY_GROUPS = [
    {"dht11", "dht22", "am2302"},
    {"esp32", "esp8266", "esp32-s3", "esp32-c3"},
    {"uno", "nano", "mega"},
    {"l298n", "l293d", "tb6612fng"},
    {"hc-sr04", "jsn-sr04t"},
]


def extract_attributes_from_text(text: str) -> Dict[str, Any]:
    """Deterministically extract technical attributes from title/snippet."""
    attrs: Dict[str, Any] = {}
    t = text or ""

    if m := PIN_RE.search(t):
        attrs["pin_count"] = int(m.group(1))
    if m := VOLT_RE.search(t):
        attrs["voltage_v"] = float(m.group(1))
    if m := AMP_RE.search(t):
        attrs["current_a"] = float(m.group(1))
    if m := WATT_RE.search(t):
        attrs["power_w"] = float(m.group(1))
    if m := PACK_RE.search(t):
        qty_str = m.group(1) or m.group(2)
        if qty_str and int(qty_str) > 0:
            attrs["pack_size"] = int(qty_str)
    if m := OHM_RE.search(t):
        val = float(m.group(1))
        mult = (m.group(2) or "").lower()
        if mult == "k":
            val *= 1000
        elif mult == "m":
            val *= 1_000_000
        attrs["resistance_ohm"] = val

    lower = t.lower()
    if m := re.search(r"\b(\d{1,2})\s*awg\b", lower):
        attrs["wire_gauge_awg"] = int(m[1])
    if "stranded" in lower:
        attrs["conductor_type"] = "stranded"
    elif re.search(r"\bsolid\s+(?:core|copper|wire|conductor)", lower):
        attrs["conductor_type"] = "solid"
    if re.search(r"heat\s*shrink|sleeve|tube", lower):
        if m := re.search(r"\b(\d+(?:\.\d+)?)\s*mm\b", lower):
            attrs["diameter_mm"] = float(m[1])
    if re.search(r"solder|tin.*lead", lower):
        if m := re.search(r"\b(\d{1,2})\s*/\s*(\d{1,2})\b", lower):
            attrs["alloy_ratio"] = f"{m[1]}/{m[2]}"
    if "cp2102" in lower:
        attrs["usb_bridge"] = "CP2102"
    elif "ch340" in lower:
        attrs["usb_bridge"] = "CH340"

    # Extract explicit model family tokens
    families = set()
    for group in FAMILY_GROUPS:
        for tok in group:
            if tok in lower:
                families.add(tok)
    if families:
        attrs["model_tokens"] = sorted(families)

    return attrs


def _tokens_for_match(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(tok) >= 2 and tok not in {"for", "with", "and", "the", "pcs", "pack"}
    }


def evaluate_product_match(
    req: RequirementSpec,
    offer: NormalizedOffer,
    user_override_approved: bool = False,
) -> ProductMatchResult:
    """Evaluate candidate offer against a RequirementSpec with deterministic hard gates."""
    combined_offer_text = f"{offer.raw_title} {offer.extracted_mpn or ''}"
    inferred_offer_attrs = extract_attributes_from_text(combined_offer_text)
    offer_attrs = {**inferred_offer_attrs, **offer.extracted_specs}

    req_text = f"{req.item_name} {req.brand or ''} {req.model_number or ''} {req.mpn or ''}"
    inferred_req_attrs = extract_attributes_from_text(req_text)
    req_hard = {**inferred_req_attrs, **req.hard_specs}

    matching: List[AttributeCheck] = []
    conflicts: List[AttributeCheck] = []
    missing: List[str] = []
    from app.normalisation.quantities import normalise_offer_quantity
    quantity_offer = normalise_offer_quantity(req, offer)
    if quantity_offer.quantity_error:
        missing.append("pack_quantity_basis: " + quantity_offer.quantity_error)

    # 1. Model family hard conflict check (e.g. DHT11 vs DHT22, ESP8266 vs ESP32)
    req_families = set(inferred_req_attrs.get("model_tokens", []))
    off_families = set(offer_attrs.get("model_tokens", []))
    # Normalize AM2302 == DHT22 alias
    if "am2302" in off_families:
        off_families.add("dht22")
    if "am2302" in req_families:
        req_families.add("dht22")

    for group in FAMILY_GROUPS:
        r_in = req_families & group
        o_in = off_families & group
        if r_in and o_in and not (r_in & o_in):
            conflicts.append(
                AttributeCheck(
                    attr="model_family",
                    required=", ".join(sorted(r_in)),
                    found=", ".join(sorted(o_in)),
                    severity="hard",
                )
            )
        elif r_in and o_in and (r_in & o_in):
            matching.append(
                AttributeCheck(
                    attr="model_family",
                    required=", ".join(sorted(r_in)),
                    found=", ".join(sorted(o_in)),
                    severity="hard",
                )
            )

    # 2. Hard technical attribute checks (pin_count, voltage_v, resistance_ohm, min power/current)
    for key in ("pin_count", "voltage_v", "resistance_ohm"):
        if key in req_hard:
            req_val = req_hard[key]
            if key in offer_attrs:
                off_val = offer_attrs[key]
                if str(req_val).lower() != str(off_val).lower():
                    conflicts.append(
                        AttributeCheck(
                            attr=key, required=req_val, found=off_val, severity="hard"
                        )
                    )
                else:
                    matching.append(
                        AttributeCheck(
                            attr=key, required=req_val, found=off_val, severity="hard"
                        )
                    )
            else:
                missing.append(key)

    # Minimum ratings: power_w / current_a (higher than or equal is usually compatible; lower is hard conflict)
    for key in ("current_a", "power_w"):
        if key in req_hard:
            req_val = float(req_hard[key])
            if key in offer_attrs:
                off_val = float(offer_attrs[key])
                if off_val < req_val:
                    conflicts.append(
                        AttributeCheck(
                            attr=key, required=f">={req_val}", found=off_val, severity="hard"
                        )
                    )
                else:
                    matching.append(
                        AttributeCheck(
                            attr=key, required=f">={req_val}", found=off_val, severity="hard"
                        )
                    )
            else:
                missing.append(key)

    # Every saved hard specification must be checked, including domain-specific ones.
    handled = {"pin_count", "voltage_v", "resistance_ohm", "current_a", "power_w", "model_tokens", "pack_size"}
    for key, req_val in req_hard.items():
        if key in handled:
            continue
        if key not in offer_attrs:
            missing.append(key)
        elif str(req_val).strip().lower() != str(offer_attrs[key]).strip().lower():
            # Numerically equivalent JSON representations (5 and 5.0) match exactly.
            from decimal import Decimal, InvalidOperation
            try:
                same = Decimal(str(req_val)) == Decimal(str(offer_attrs[key]))
            except InvalidOperation:
                same = False
            if same:
                matching.append(AttributeCheck(attr=key, required=req_val, found=offer_attrs[key], severity="hard"))
            else:
                conflicts.append(AttributeCheck(attr=key, required=req_val, found=offer_attrs[key], severity="hard"))
        else:
            matching.append(AttributeCheck(attr=key, required=req_val, found=offer_attrs[key], severity="hard"))

    # 3. Soft preference checks (e.g. USB bridge CP2102 vs CH340)
    soft_conflicts: List[AttributeCheck] = []
    for key, req_val in req.soft_prefs.items():
        if key in offer_attrs:
            off_val = offer_attrs[key]
            if str(req_val).lower() != str(off_val).lower():
                soft_conflicts.append(
                    AttributeCheck(
                        attr=key, required=req_val, found=off_val, severity="soft"
                    )
                )
            else:
                matching.append(
                    AttributeCheck(
                        attr=key, required=req_val, found=off_val, severity="soft"
                    )
                )

    # 4. Exact MPN check
    mpn_exact = False
    if req.mpn and offer.extracted_mpn:
        if req.mpn.strip().lower() == offer.extracted_mpn.strip().lower():
            mpn_exact = True
            matching.append(
                AttributeCheck(
                    attr="mpn", required=req.mpn, found=offer.extracted_mpn, severity="hard"
                )
            )

    # 5. Token overlap check to avoid totally unrelated products
    req_tokens = _tokens_for_match(req_text)
    off_tokens = _tokens_for_match(combined_offer_text)
    overlap = len(req_tokens & off_tokens) / max(1, len(req_tokens))

    # Decision classification (hard mismatches ALWAYS override similarity)
    if conflicts:
        reason_parts = [f"{c.attr}: required {c.required}, found {c.found}" for c in conflicts]
        return ProductMatchResult(
            offer_id=offer.id,
            requirement_id=req.id or offer.requirement_id,
            match_status=MatchStatus.INCOMPATIBLE,
            matching_attributes=matching,
            conflicting_attributes=conflicts + soft_conflicts,
            missing_attributes=missing,
            decision_reason="Rejected due to hard specification mismatch: " + "; ".join(reason_parts),
            user_override_approved=False,
        )

    if overlap < 0.25 and not mpn_exact:
        return ProductMatchResult(
            offer_id=offer.id,
            requirement_id=req.id or offer.requirement_id,
            match_status=MatchStatus.INCOMPATIBLE,
            matching_attributes=matching,
            conflicting_attributes=soft_conflicts,
            missing_attributes=missing,
            decision_reason=f"Rejected due to low product identity overlap ({overlap:.2f}) with requirement '{req.item_name}'.",
            user_override_approved=False,
        )

    if missing:
        return ProductMatchResult(
            offer_id=offer.id,
            requirement_id=req.id or offer.requirement_id,
            match_status=MatchStatus.INSUFFICIENT_EVIDENCE,
            matching_attributes=matching,
            conflicting_attributes=soft_conflicts,
            missing_attributes=missing,
            decision_reason="Cannot verify mandatory specifications: missing " + ", ".join(missing) + ".",
            user_override_approved=user_override_approved,
        )

    if soft_conflicts:
        reason_parts = [f"{c.attr}: preferred {c.required}, found {c.found}" for c in soft_conflicts]
        return ProductMatchResult(
            offer_id=offer.id,
            requirement_id=req.id or offer.requirement_id,
            match_status=MatchStatus.POTENTIAL_ALTERNATIVE,
            matching_attributes=matching,
            conflicting_attributes=soft_conflicts,
            missing_attributes=missing,
            decision_reason="Potential alternative requiring approval: " + "; ".join(reason_parts),
            user_override_approved=user_override_approved,
        )

    if mpn_exact or (overlap >= 0.65 and not missing):
        return ProductMatchResult(
            offer_id=offer.id,
            requirement_id=req.id or offer.requirement_id,
            match_status=MatchStatus.EXACT_MATCH if mpn_exact else MatchStatus.SPEC_EQUIVALENT,
            matching_attributes=matching,
            conflicting_attributes=[],
            missing_attributes=[],
            decision_reason=(
                "Exact MPN and specification match."
                if mpn_exact
                else "All verified specifications satisfy the requirement."
            ),
            user_override_approved=user_override_approved,
        )

    return ProductMatchResult(
        offer_id=offer.id,
        requirement_id=req.id or offer.requirement_id,
        match_status=MatchStatus.SPEC_EQUIVALENT if req.allow_equivalents else MatchStatus.POTENTIAL_ALTERNATIVE,
        matching_attributes=matching,
        conflicting_attributes=[],
        missing_attributes=missing,
        decision_reason="Specification-compliant equivalent candidate.",
        user_override_approved=user_override_approved,
    )

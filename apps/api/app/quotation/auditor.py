"""Quotation Intelligence Engine — Deterministic Arithmetic & Market Auditor.

AI parses unstructured quotation documents; deterministic Decimal/paise Python
computes every line total, tax, subtotal, discrepancy, duplicate check, and
market benchmark comparison. Never classifies high prices as fraud.
"""

import re
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional, Tuple

from app.agents.llm_adapter import LLMAdapter
from app.matching.equivalence import extract_attributes_from_text
from app.normalisation.landed_cost import (
    compute_tax_split_paise,
    effective_pack_price_paise,
    inr_to_paise,
    paise_to_inr_str,
)
from app.schemas import (
    MatchStatus,
    NormalizedOffer,
    ProductMatchResult,
    QuoteAuditClass,
    QuotationAuditReport,
    QuotationLineAudit,
    RequirementSpec,
)


def _deterministic_quote_line_parser(raw_text: str) -> Tuple[Optional[str], Optional[int], Optional[int], Optional[int], Optional[int], List[Dict]]:
    """Fallback regex/table parser for plain-text or CSV-like supplier quotations."""
    supplier_name = None
    if m := re.search(r"(?:from|supplier|vendor|m/s)\s*[:\-]\s*(.+)", raw_text, re.IGNORECASE):
        supplier_name = m.group(1).strip().splitlines()[0][:80]

    declared_sub = None
    declared_tax = None
    declared_ship = None
    declared_total = None

    if m := re.search(r"^\s*sub\s*total\s*[:\-]?\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d{1,2})?)", raw_text, re.IGNORECASE | re.MULTILINE):
        declared_sub = inr_to_paise(m.group(1).replace(",", ""))
    if m := re.search(r"^\s*(?:gst|tax)\s*(?:@\s*\d+%?)?\s*[:\-]?\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d{1,2})?)", raw_text, re.IGNORECASE | re.MULTILINE):
        declared_tax = inr_to_paise(m.group(1).replace(",", ""))
    if m := re.search(r"^\s*(?:shipping(?:\s*&\s*handling)?|freight|delivery\s*(?:charges?|fees?))\s*[:\-]?\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d{1,2})?)", raw_text, re.IGNORECASE | re.MULTILINE):
        declared_ship = inr_to_paise(m.group(1).replace(",", ""))
    if m := re.search(r"(?:grand\s*total|total\s*amount|net\s*payable)\s*[:\-]?\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d{1,2})?)", raw_text, re.IGNORECASE):
        declared_total = inr_to_paise(m.group(1).replace(",", ""))

    lines: List[Dict] = []
    default_tax_bps = 1800 if "18%" in raw_text else None
    default_tax_incl = False if ("excl" in raw_text.lower() or "+ gst" in raw_text.lower()) else None

    for raw_line in raw_text.splitlines():
        ln = raw_line.strip()
        if not ln:
            continue
        if "|" in ln:
            parts = [p.strip() for p in ln.split("|") if p.strip()]
            # Expect [line_no?, description, qty, unit_price, line_total]
            if len(parts) >= 4:
                if parts[0].isdigit() and len(parts) >= 5:
                    line_no_val = int(parts[0])
                    desc, qty_s, unit_s, total_s = parts[1], parts[2], parts[3], parts[4]
                else:
                    line_no_val = len(lines) + 1
                    desc, qty_s, unit_s, total_s = parts[0], parts[1], parts[2], parts[3]
                if desc.casefold() in {"description", "item", "item description", "subtotal", "total"}:
                    continue
                try:
                    quantity = re.fullmatch(r"(\d+(?:\.0+)?)\s*(?:pcs?|pieces?|units?)?", qty_s.replace(",", ""), re.IGNORECASE)
                    if quantity is None or Decimal(quantity.group(1)) <= 0:
                        raise ValueError("Quantity must be a positive whole number")
                    qty = int(Decimal(quantity.group(1)))
                    def amount(value):
                        cleaned = re.sub(r"^(?:₹|rs\.?|inr)\s*|\s*(?:₹|rs\.?|inr)$", "", value.strip(), flags=re.IGNORECASE)
                        if not re.fullmatch(r"\d[\d,]*(?:\.\d{1,2})?", cleaned):
                            raise ValueError("Prices must be non-negative INR amounts with at most two decimal places")
                        return inr_to_paise(cleaned.replace(",", ""))
                    unit_p = amount(unit_s)
                    tot_p = amount(total_s)
                    lines.append(
                        {
                            "line_no": line_no_val,
                            "raw_description": desc,
                            "quantity": qty,
                            "unit_price_paise": unit_p,
                            "declared_line_total_paise": tot_p,
                            "tax_rate_bps": default_tax_bps,
                            "tax_inclusive": default_tax_incl,
                        }
                    )
                except ValueError as exc:
                    raise ValueError(f"Quotation line {line_no_val}: use a positive whole-number quantity and non-negative INR prices with at most two decimal places.") from exc

    return supplier_name, declared_sub, declared_tax, declared_ship, declared_total, lines


def parse_and_audit_quotation(
    project_id: str,
    raw_text: str,
    llm: LLMAdapter,
    redact_pii: bool = True,
) -> Tuple[QuotationAuditReport, List[RequirementSpec]]:
    """Parse a supplier quotation, deterministically verify arithmetic, and extract requirements."""
    llm_quote, was_redacted = llm.extract_quotation_structured(raw_text, redact_pii=redact_pii)

    supplier_name: Optional[str] = None
    quote_number: Optional[str] = None
    declared_sub: Optional[int] = None
    declared_tax: Optional[int] = None
    declared_ship: Optional[int] = None
    declared_total: Optional[int] = None
    payment_terms: Optional[str] = None
    warranty_terms: Optional[str] = None
    delivery_terms: Optional[str] = None
    raw_lines: List[Dict] = []

    if llm_quote and llm_quote.lines:
        supplier_name = llm_quote.supplier_name_raw
        quote_number = llm_quote.quote_number
        declared_sub = inr_to_paise(llm_quote.declared_subtotal_inr) if llm_quote.declared_subtotal_inr is not None else None
        declared_tax = inr_to_paise(llm_quote.declared_tax_inr) if llm_quote.declared_tax_inr is not None else None
        declared_ship = inr_to_paise(llm_quote.declared_shipping_inr) if llm_quote.declared_shipping_inr is not None else None
        declared_total = inr_to_paise(llm_quote.declared_total_inr) if llm_quote.declared_total_inr is not None else None
        payment_terms = llm_quote.payment_terms
        warranty_terms = llm_quote.warranty_terms
        delivery_terms = llm_quote.delivery_terms
        for ln in llm_quote.lines:
            raw_lines.append(
                {
                    "line_no": ln.line_no,
                    "raw_description": ln.raw_description,
                    "extracted_mpn": ln.extracted_mpn,
                    "quantity": ln.quantity,
                    "pack_size": ln.pack_size,
                    "unit_price_paise": inr_to_paise(ln.quoted_unit_price_inr),
                    "tax_rate_bps": int((Decimal(str(ln.tax_rate_pct)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if ln.tax_rate_pct is not None else None,
                    "tax_inclusive": ln.tax_inclusive,
                    "declared_line_total_paise": (
                        inr_to_paise(ln.declared_line_total_inr)
                        if ln.declared_line_total_inr is not None
                        else None
                    ),
                }
            )
    else:
        parsed = _deterministic_quote_line_parser(raw_text)
        supplier_name, declared_sub, declared_tax, declared_ship, declared_total, raw_lines = parsed  # type: ignore[misc]

    # Deterministic arithmetic audit
    audited_lines: List[QuotationLineAudit] = []
    requirements: List[RequirementSpec] = []
    seen_descriptions: Dict[str, int] = {}
    duplicate_lines: List[str] = []
    missing_spec_lines: List[int] = []

    computed_subtotal = 0
    computed_tax = 0

    for item in raw_lines:
        qty = item["quantity"]
        unit_p = item["unit_price_paise"]
        computed_line = qty * unit_p
        computed_subtotal += computed_line

        tax_bps = item.get("tax_rate_bps")
        tax_incl = item.get("tax_inclusive")
        if tax_bps and tax_incl is False:
            line_tax = int(
                (Decimal(computed_line) * Decimal(tax_bps) / Decimal("10000")).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
            computed_tax += line_tax

        decl_line = item.get("declared_line_total_paise")
        desc = item["raw_description"]
        norm_desc = re.sub(r"\s+", " ", desc.lower()).strip()

        notes: List[str] = []
        classification = QuoteAuditClass.REASONABLE

        if decl_line is not None and decl_line != computed_line:
            diff = decl_line - computed_line
            classification = QuoteAuditClass.VERIFIED_DISCREPANCY
            notes.append(
                f"Line arithmetic discrepancy: printed {paise_to_inr_str(decl_line)} vs computed {qty} x {paise_to_inr_str(unit_p)} = {paise_to_inr_str(computed_line)} (delta {paise_to_inr_str(diff)})."
            )

        if norm_desc in seen_descriptions:
            dup_msg = f"Line {item['line_no']} duplicates Line {seen_descriptions[norm_desc]} ('{desc}')"
            duplicate_lines.append(dup_msg)
            notes.append(dup_msg)
            if classification == QuoteAuditClass.REASONABLE:
                classification = QuoteAuditClass.REQUIRES_CLARIFICATION
        else:
            seen_descriptions[norm_desc] = item["line_no"]

        attrs = extract_attributes_from_text(f"{desc} {item.get('extracted_mpn') or ''}")
        unknown_specs = []
        if "esp32" in norm_desc and "pin_count" not in attrs:
            unknown_specs.append("pin_count (30-pin vs 38-pin)")
        if "soldering" in norm_desc and "power_w" not in attrs:
            unknown_specs.append("wattage / temperature-control rating")
        if unknown_specs:
            missing_spec_lines.append(item["line_no"])
            notes.append(f"Missing critical specs: {', '.join(unknown_specs)}.")
            if classification == QuoteAuditClass.REASONABLE:
                classification = QuoteAuditClass.MISSING_INFO

        if tax_incl is None:
            notes.append("Tax inclusion status (incl. vs excl. GST) not explicitly stated on line.")

        if not notes:
            notes.append("Arithmetic verified; ready for live market benchmark.")

        audited_lines.append(
            QuotationLineAudit(
                line_no=item["line_no"],
                raw_description=desc,
                extracted_mpn=item.get("extracted_mpn"),
                quantity=qty,
                pack_size=item.get("pack_size", 1),
                quoted_unit_price_paise=unit_p,
                tax_rate_bps=tax_bps,
                tax_inclusive=tax_incl,
                declared_line_total_paise=decl_line,
                computed_line_total_paise=computed_line,
                audit_classification=classification,
                audit_notes=" ".join(notes),
            )
        )

        clean_attrs = {k: v for k, v in attrs.items() if k not in {"model_tokens", "pack_size"}}
        requirements.append(
            RequirementSpec(
                id=str(uuid.uuid4()),
                item_name=desc,
                mpn=item.get("extracted_mpn"),
                quantity=qty,
                hard_specs=clean_attrs,
                unknown_fields=unknown_specs,
            )
        )

    ship_paise = declared_ship or 0
    if declared_tax is not None and computed_tax == 0 and any(l.tax_inclusive is False for l in audited_lines):
        computed_tax = declared_tax

    computed_total = computed_subtotal + computed_tax + ship_paise
    discrepancy = (declared_total - computed_total) if declared_total is not None else 0

    report = QuotationAuditReport(
        quotation_id=str(uuid.uuid4()),
        project_id=project_id,
        supplier_name_raw=supplier_name,
        quote_number=quote_number,
        declared_subtotal_paise=declared_sub,
        computed_subtotal_paise=computed_subtotal,
        declared_tax_paise=declared_tax,
        computed_tax_paise=computed_tax,
        declared_shipping_paise=declared_ship,
        declared_total_paise=declared_total,
        computed_total_paise=computed_total,
        arithmetic_discrepancy_paise=discrepancy,
        duplicate_lines=duplicate_lines,
        missing_spec_lines=missing_spec_lines,
        payment_terms=payment_terms,
        warranty_terms=warranty_terms,
        delivery_terms=delivery_terms,
        lines=audited_lines,
        redacted_before_llm=was_redacted,
    )
    return report, requirements


def enrich_quotation_with_market_benchmarks(
    report: QuotationAuditReport,
    requirements: List[RequirementSpec],
    offers_by_req: Dict[str, List[NormalizedOffer]],
    matches_by_offer: Dict[str, ProductMatchResult],
) -> QuotationAuditReport:
    """Compare audited quotation lines against verified live market offers."""
    updated_lines: List[QuotationLineAudit] = []

    for idx, line in enumerate(report.lines):
        if idx >= len(requirements):
            updated_lines.append(line)
            continue
        req = requirements[idx]
        req_id = req.id or ""
        req_offers = offers_by_req.get(req_id, [])

        # Find best verified equivalent offer
        equiv_offers = []
        non_equiv_cheaper = []
        for off in req_offers:
            m = matches_by_offer.get(off.id)
            if not m:
                continue
            unit_gross = effective_pack_price_paise(off, 1, claim_itc=False)
            if unit_gross is None:
                continue
            per_unit_gross = int((Decimal(unit_gross) / off.pack_size).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            if m.match_status in {MatchStatus.EXACT_MATCH, MatchStatus.SPEC_EQUIVALENT}:
                equiv_offers.append((per_unit_gross, off))
            elif m.match_status == MatchStatus.INCOMPATIBLE:
                non_equiv_cheaper.append((per_unit_gross, off, m))

        if not equiv_offers:
            note = line.audit_notes + " No verified equivalent public market offer found yet."
            cls = line.audit_classification
            if cls == QuoteAuditClass.REASONABLE:
                cls = QuoteAuditClass.REQUIRES_CLARIFICATION
            updated_lines.append(
                line.model_copy(update={"audit_classification": cls, "audit_notes": note.strip()})
            )
            continue

        equiv_offers.sort(key=lambda x: x[0])
        best_mkt_unit_gross, best_off = equiv_offers[0]

        # Normalise quoted unit price to gross for fair comparison
        tax_known = line.tax_inclusive is True or (line.tax_inclusive is False and line.tax_rate_bps is not None)
        quoted_gross = compute_tax_split_paise(line.quoted_unit_price_paise, line.tax_inclusive, line.tax_rate_bps)[0] if tax_known else None
        delta_per_unit = quoted_gross - best_mkt_unit_gross if quoted_gross is not None else None
        cls = line.audit_classification
        note_parts = [line.audit_notes]

        if delta_per_unit is None:
            if cls == QuoteAuditClass.REASONABLE:
                cls = QuoteAuditClass.REQUIRES_CLARIFICATION
            note_parts.append("Confirm quotation GST inclusion and rate before comparing prices; no tax rate has been assumed.")
        elif delta_per_unit > max(1500, best_mkt_unit_gross // 10):
            if cls != QuoteAuditClass.VERIFIED_DISCREPANCY:
                cls = (
                    QuoteAuditClass.NON_EQUIVALENT
                    if req.unknown_fields
                    else QuoteAuditClass.POTENTIAL_SAVINGS
                )
            note_parts.append(
                f"Market benchmark ({best_off.supplier_name}): {paise_to_inr_str(best_mkt_unit_gross)}/unit incl. GST "
                f"vs quoted {paise_to_inr_str(quoted_gross)}/unit (potential variance: {paise_to_inr_str(delta_per_unit)}/unit; verify warranty/service terms before assuming overcharge)."
            )
        elif cls == QuoteAuditClass.REASONABLE:
            note_parts.append(
                f"Reasonable within available market evidence ({best_off.supplier_name}: {paise_to_inr_str(best_mkt_unit_gross)}/unit)."
            )

        updated_lines.append(
            line.model_copy(
                update={
                    "market_benchmark_paise": best_mkt_unit_gross,
                    "market_benchmark_url": best_off.offer_url,
                    "audit_classification": cls,
                    "audit_notes": " ".join(note_parts).strip(),
                }
            )
        )

    return report.model_copy(update={"lines": updated_lines})

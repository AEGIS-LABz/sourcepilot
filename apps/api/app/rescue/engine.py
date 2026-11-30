"""Procurement Stress Test & Adaptive Rescue Engine.

Simulates supplier outages, stockouts, price hikes, budget cuts, quantity increases,
or stricter supplier caps, triggers targeted delta research only if candidate pools
fall short, re-solves CP-SAT, and builds an explainable plan diff report.
"""

import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from app.normalisation.landed_cost import normalise_offer_pricing, paise_to_inr_str
from app.optimiser.solver import optimise_procurement
from app.research.coordinator import ResearchOrchestrator
from app.schemas import (
    MatchStatus,
    NormalizedOffer,
    ProductMatchResult,
    ProjectConstraints,
    PurchasingPlan,
    RequirementSpec,
    RescuePerturbation,
    RescueResponse,
    StockStatus,
)
from app.scrapingdog.client import ScrapingdogClient


async def run_procurement_rescue(
    project_id: str,
    requirements: List[RequirementSpec],
    offers_by_req: Dict[str, List[NormalizedOffer]],
    matches_by_offer: Dict[str, ProductMatchResult],
    constraints: ProjectConstraints,
    baseline_plan: Optional[PurchasingPlan],
    perturbations: RescuePerturbation,
    scrapingdog_client: Optional[ScrapingdogClient] = None,
) -> RescueResponse:
    """Apply scenario perturbations without mutating original evidence snapshots."""
    # Deep-copy scenario requirements & constraints
    sim_reqs: List[RequirementSpec] = []
    for r in requirements:
        rid = r.id or ""
        new_qty = perturbations.quantity_overrides.get(rid, r.quantity)
        sim_reqs.append(r.model_copy(update={"quantity": new_qty}))

    sim_constraints = constraints.model_copy(
        update={
            "budget_paise": (
                perturbations.new_budget_paise
                if perturbations.new_budget_paise is not None
                else constraints.budget_paise
            ),
            "max_suppliers": (
                perturbations.new_max_suppliers
                if perturbations.new_max_suppliers is not None
                else constraints.max_suppliers
            ),
            "delivery_deadline_days": (
                perturbations.new_deadline_days
                if perturbations.new_deadline_days is not None
                else constraints.delivery_deadline_days
            ),
            "excluded_supplier_domains": list(
                set(constraints.excluded_supplier_domains)
                | set(perturbations.disabled_suppliers)
            ),
        }
    )

    sim_offers_by_req: Dict[str, List[NormalizedOffer]] = {}
    sim_matches: Dict[str, ProductMatchResult] = dict(matches_by_offer)
    reqs_needing_delta: List[RequirementSpec] = []

    for r in sim_reqs:
        rid = r.id or ""
        updated_list: List[NormalizedOffer] = []
        surviving_valid = 0
        for off in offers_by_req.get(rid, []):
            new_off = off.model_copy(deep=True)
            if off.id in perturbations.out_of_stock_offers:
                new_off.stock_status = StockStatus.OUT_OF_STOCK
            if off.supplier_domain in perturbations.disabled_suppliers:
                new_off.stock_status = StockStatus.OUT_OF_STOCK

            # Apply price multiplier by supplier domain or offer_id
            mult = perturbations.price_multipliers.get(
                off.id, perturbations.price_multipliers.get(off.supplier_domain, 1.0)
            )
            if mult != 1.0 and new_off.unit_pack_price_paise is not None:
                multiplier = Decimal(str(mult))
                def scaled(price):
                    return int((Decimal(price) * multiplier).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                new_off.unit_pack_price_paise = scaled(new_off.unit_pack_price_paise)
                new_off.price_tiers = [tier.model_copy(update={"unit_pack_price_paise": scaled(tier.unit_pack_price_paise)}) for tier in new_off.price_tiers]
                new_off = normalise_offer_pricing(new_off)

            if off.id in perturbations.rejected_alternative_offer_ids and off.id in sim_matches:
                sim_matches[off.id] = sim_matches[off.id].model_copy(
                    update={"user_override_approved": False}
                )

            m = sim_matches.get(new_off.id)
            if (
                new_off.stock_status != StockStatus.OUT_OF_STOCK
                and new_off.supplier_domain not in sim_constraints.excluded_supplier_domains
                and m
                and m.match_status in {MatchStatus.EXACT_MATCH, MatchStatus.SPEC_EQUIVALENT}
            ):
                surviving_valid += 1
            updated_list.append(new_off)

        sim_offers_by_req[rid] = updated_list
        if surviving_valid == 0:
            reqs_needing_delta.append(r)

    delta_credits = 0
    if reqs_needing_delta and scrapingdog_client and scrapingdog_client.has_api_key:
        orch = ResearchOrchestrator(client=scrapingdog_client)
        delta_offers, delta_matches, telemetry = await orch.research_requirements(
            reqs_needing_delta, sim_constraints, max_urls_per_item=3
        )
        delta_credits = telemetry.credits_consumed
        for rid, new_offs in delta_offers.items():
            sim_offers_by_req.setdefault(rid, []).extend(new_offs)
        sim_matches.update(delta_matches)

    revised_opt = optimise_procurement(
        project_id=project_id,
        requirements=sim_reqs,
        offers_by_req=sim_offers_by_req,
        matches_by_offer=sim_matches,
        constraints=sim_constraints,
        allow_partial=True,
    )

    revised_best = next(
        (p for p in revised_opt.plans if p.is_recommended),
        revised_opt.plans[0] if revised_opt.plans else None,
    )

    cost_delta: Optional[int] = None
    switched_items: List[Dict[str, Any]] = []

    if baseline_plan and revised_best:
        cost_delta = revised_best.total_known_cost_paise - baseline_plan.total_known_cost_paise
        base_by_req = {li.requirement_id: li for li in baseline_plan.line_items}
        rev_by_req = {li.requirement_id: li for li in revised_best.line_items}

        for r in sim_reqs:
            rid = r.id or ""
            b_li = base_by_req.get(rid)
            r_li = rev_by_req.get(rid)
            if b_li and r_li and (b_li.supplier_domain != r_li.supplier_domain or b_li.line_subtotal_paise != r_li.line_subtotal_paise):
                switched_items.append(
                    {
                        "item_name": r.item_name,
                        "previous_supplier": b_li.supplier_name,
                        "new_supplier": r_li.supplier_name,
                        "previous_cost_paise": b_li.line_subtotal_paise,
                        "new_cost_paise": r_li.line_subtotal_paise,
                        "reason": (
                            f"Simulated disruption on {b_li.supplier_name}; switched to {r_li.supplier_name}"
                            if b_li.supplier_domain != r_li.supplier_domain
                            else "Quantity or price tier adjusted under scenario"
                        ),
                    }
                )
            elif b_li and not r_li:
                switched_items.append(
                    {
                        "item_name": r.item_name,
                        "previous_supplier": b_li.supplier_name,
                        "new_supplier": "UNCOVERED",
                        "previous_cost_paise": b_li.line_subtotal_paise,
                        "new_cost_paise": 0,
                        "reason": "No surviving verified supplier under simulated scenario.",
                    }
                )

    summary_parts = ["Simulated scenario (non-destructive; original evidence unchanged)."]
    if perturbations.disabled_suppliers:
        summary_parts.append(f"Disabled suppliers: {', '.join(perturbations.disabled_suppliers)}.")
    if perturbations.new_budget_paise is not None:
        summary_parts.append(f"Budget cap set to {paise_to_inr_str(perturbations.new_budget_paise)}.")
    if cost_delta is not None:
        sign = "+" if cost_delta > 0 else ""
        summary_parts.append(f"Revised landed cost delta: {sign}{paise_to_inr_str(cost_delta)}.")
    if switched_items:
        summary_parts.append(f"{len(switched_items)} line item(s) switched or repriced.")
    elif not revised_best:
        summary_parts.append("No feasible plan under simulated constraints; see infeasibility diagnosis.")

    return RescueResponse(
        scenario_id=str(uuid.uuid4()),
        baseline_plan=baseline_plan,
        revised_optimisation=revised_opt,
        cost_delta_paise=cost_delta,
        switched_items=switched_items,
        change_summary=" ".join(summary_parts),
        delta_credits_used=delta_credits,
    )

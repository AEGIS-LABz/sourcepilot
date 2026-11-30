"""Mathematical Procurement Optimisation Engine using Google OR-Tools CP-SAT.

Solves multi-item, multi-supplier order allocation over integer pack counts,
quantity-discount tiers, MOQ/MOV rules, conditional shipping thresholds,
supplier-count limits, and budget caps—with zero Big-M numerical instability.
"""

import math
import time
import uuid
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

from ortools.sat.python import cp_model
from pydantic import ValidationError

from app.normalisation.landed_cost import (
    critical_evidence_coverage,
    effective_pack_price_paise,
    has_verified_critical_evidence,
    has_verified_field_evidence,
    normalise_offer_pricing,
    paise_to_inr_str,
)
from app.schemas import (
    MatchStatus,
    NormalizedOffer,
    OptimisationResponse,
    OptimisationWeights,
    PlanLineAllocation,
    ProductMatchResult,
    ProjectConstraints,
    PurchasingPlan,
    RequirementSpec,
    StockStatus,
    StrategyName,
    SupplierOrderSummary,
)
from app.normalisation.quantities import prepare_quantity_inputs


STRATEGY_LABELS = {
    StrategyName.CHEAPEST_COMPLETE: "Cheapest Complete Order",
    StrategyName.SUPPLIER_CONSOLIDATION: "Supplier Consolidation",
    StrategyName.VERIFIED_FIRST: "Verified-First Procurement",
    StrategyName.FASTEST_VERIFIED: "Fastest Verified Delivery",
    StrategyName.BALANCED_PARETO: "Balanced Procurement",
}


class OptimisationInputError(ValueError):
    """Input exceeds the supported financial or safe integer model domain."""


MODEL_INTEGER_LIMIT = (1 << 60) - 1


def _checked_model_bound(value: int, label: str) -> int:
    if not 0 <= value <= MODEL_INTEGER_LIMIT:
        raise OptimisationInputError(f"{label} exceeds the safe integer optimisation range. Reduce quantities, prices or priority weights.")
    return value


def _validate_solver_inputs(requirements, offers_by_req, constraints, weights=None):
    # Revalidate copies/imported snapshots too; model_copy(update=...) deliberately
    # bypasses Pydantic validation and must never reach OR-Tools unchecked.
    try:
        for req in requirements:
            RequirementSpec.model_validate(req.model_dump())
        for candidates in offers_by_req.values():
            for offer in candidates:
                NormalizedOffer.model_validate(offer.model_dump())
        ProjectConstraints.model_validate(constraints.model_dump())
        OptimisationWeights.model_validate(weights or {})
    except ValidationError as exc:
        raise OptimisationInputError("Inputs exceed supported quantity, price, stock, tier, tax or priority limits. Review the imported values.") from exc


def compute_naive_baseline(
    requirements: List[RequirementSpec],
    offers_by_req: Dict[str, List[NormalizedOffer]],
    matches_by_offer: Dict[str, ProductMatchResult],
    claim_itc: bool = False,
) -> Optional[Dict[str, Any]]:
    """Compute naive lowest-displayed-unit-price baseline (with real shipping & pack costs).

    Shows what happens if a buyer blindly picks the lowest per-unit offer per item
    without complete-order optimisation.
    """
    total_items = 0
    offers_by_req, matches_by_offer = prepare_quantity_inputs(requirements, offers_by_req, matches_by_offer)
    supplier_subtotals: Dict[str, int] = defaultdict(int)
    supplier_shipping_meta: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
    allocations = []

    for req in requirements:
        req_id = req.id or ""
        candidates = []
        for raw_off in offers_by_req.get(req_id, []):
            off = normalise_offer_pricing(raw_off)
            if not off.is_demo_cached and not has_verified_field_evidence(off, "shipping"):
                off = off.model_copy(update={"base_shipping_paise": None, "free_shipping_threshold_paise": None})
            if off.quantity_error:
                continue
            m = matches_by_offer.get(off.id)
            if m and m.user_dismissed:
                continue
            if not m or m.match_status not in {
                MatchStatus.EXACT_MATCH,
                MatchStatus.SPEC_EQUIVALENT,
            }:
                if not (m and m.user_override_approved):
                    continue
            if off.stock_status == StockStatus.OUT_OF_STOCK:
                continue
            unit_p = effective_pack_price_paise(off, 1, claim_itc=claim_itc)
            if unit_p is None:
                continue
            per_unit = Fraction(unit_p, off.pack_size)
            candidates.append((per_unit, off))

        if not candidates:
            return None

        candidates.sort(key=lambda x: x[0])
        _, chosen = candidates[0]
        packs = max(chosen.moq_packs, math.ceil(req.quantity / chosen.pack_size))
        if (
            chosen.available_stock_packs is not None
            and packs > chosen.available_stock_packs
        ):
            # Naive buyer might pick an offer without checking stock cap; still try next or cap
            pass

        pack_price = effective_pack_price_paise(chosen, packs, claim_itc=claim_itc) or 0
        line_sub = packs * pack_price
        total_items += line_sub
        supplier_subtotals[chosen.supplier_domain] += line_sub
        supplier_shipping_meta[chosen.supplier_domain] = (
            chosen.base_shipping_paise,
            chosen.free_shipping_threshold_paise,
        )
        allocations.append(
            {
                "item_name": req.item_name,
                "supplier": chosen.supplier_domain,
                "line_subtotal_paise": line_sub,
            }
        )

    total_shipping = 0
    for dom, sub in supplier_subtotals.items():
        base_ship, thresh = supplier_shipping_meta[dom]
        if base_ship is not None:
            if thresh is not None and sub >= thresh:
                continue
            total_shipping += base_ship

    return {
        "total_paise": total_items + total_shipping,
        "items_paise": total_items,
        "shipping_paise": total_shipping,
        "supplier_count": len(supplier_subtotals),
        "allocations": allocations,
        "shipping_unknown": any(meta[0] is None for meta in supplier_shipping_meta.values()),
    }


def _useful_pack_bound(req: RequirementSpec, offer: NormalizedOffer, supplier: NormalizedOffer,
                       constraints: ProjectConstraints) -> int:
    """Bound permitted excess purchases without excluding cheaper bundles.

    Beyond demand/MOQ, the last tier boundary and the largest supplier threshold
    divided by the smallest positive pack price, extra packs cannot improve any
    constraint or reduce cost. Zero-price tiers need only their first pack count.
    Stock remains a hard cap. Unknown depth is a conditional, unverified offer.
    """
    demand = (req.quantity + offer.pack_size - 1) // offer.pack_size
    bound = max(demand, offer.moq_packs)
    if constraints.allow_cost_saving_overbuy:
        boundaries = {1, offer.moq_packs}
        for tier in offer.price_tiers:
            boundaries.add(tier.min_packs)
            if tier.max_packs is not None:
                boundaries.add(tier.max_packs + 1)
        prices = [effective_pack_price_paise(offer, packs, constraints.claim_itc) for packs in boundaries]
        positive = [price for price in prices if price is not None and price > 0]
        threshold = max(supplier.mov_paise, supplier.free_shipping_threshold_paise or 0)
        if positive:
            bound = max(bound, (threshold + min(positive) - 1) // min(positive))
        bound = max(bound, max(boundaries))
    if offer.available_stock_packs is not None:
        bound = min(bound, offer.available_stock_packs)
    return bound


def _solve_single_strategy(
    strategy: StrategyName,
    requirements: List[RequirementSpec],
    offers_by_req: Dict[str, List[NormalizedOffer]],
    matches_by_offer: Dict[str, ProductMatchResult],
    constraints: ProjectConstraints,
    weights: Optional[Dict[str, float]] = None,
    timeout_s: float = 5.0,
    allow_partial: bool = False,
) -> Tuple[str, Optional[PurchasingPlan], List[str]]:
    """Build and solve one CP-SAT model for a given procurement strategy."""
    _validate_solver_inputs(requirements, offers_by_req, constraints, weights)
    offers_by_req, matches_by_offer = prepare_quantity_inputs(requirements, offers_by_req, matches_by_offer)
    model = cp_model.CpModel()
    weights = weights or {"cost": 1.0, "suppliers": 15000.0, "evidence": 25000.0, "speed": 5000.0}

    # Filter eligible offers for this strategy
    eligible_by_req: Dict[str, List[NormalizedOffer]] = {}
    for req in requirements:
        req_id = req.id or ""
        valid_offers: List[NormalizedOffer] = []
        for raw_off in offers_by_req.get(req_id, []):
            off = normalise_offer_pricing(raw_off)
            if not off.is_demo_cached and not has_verified_field_evidence(off, "shipping"):
                off = off.model_copy(update={"base_shipping_paise": None, "free_shipping_threshold_paise": None})
            if off.quantity_error:
                continue
            if off.unit_pack_price_paise is None or off.pricing_requires_refresh:
                continue
            if off.stock_status == StockStatus.OUT_OF_STOCK:
                continue
            if constraints.excluded_supplier_domains and off.supplier_domain in constraints.excluded_supplier_domains:
                continue
            if constraints.approved_supplier_domains and off.supplier_domain not in constraints.approved_supplier_domains:
                continue
            if constraints.require_gst_invoice and off.gst_invoice_supported is False:
                continue

            match = matches_by_offer.get(off.id)
            if not match or match.user_dismissed:
                continue
            if match.match_status == MatchStatus.INCOMPATIBLE:
                continue
            if match.match_status == MatchStatus.POTENTIAL_ALTERNATIVE and not match.user_override_approved:
                continue
            if match.match_status == MatchStatus.INSUFFICIENT_EVIDENCE and not match.user_override_approved:
                continue

            if strategy in {StrategyName.VERIFIED_FIRST, StrategyName.FASTEST_VERIFIED}:
                verified, _ = has_verified_critical_evidence(off)
                if not verified:
                    continue
                if constraints.require_gst_invoice and off.gst_invoice_supported is not True:
                    continue

            if strategy == StrategyName.FASTEST_VERIFIED:
                if off.estimated_delivery_days is None or not has_verified_field_evidence(off, "delivery_estimate"):
                    continue

            if (
                constraints.delivery_deadline_days is not None
                and (off.estimated_delivery_days is None
                     or off.estimated_delivery_days > constraints.delivery_deadline_days
                     or not has_verified_field_evidence(off, "delivery_estimate"))
            ):
                continue

            valid_offers.append(off)
        eligible_by_req[req_id] = valid_offers

    uncovered_reqs = [r.id or "" for r in requirements if not eligible_by_req.get(r.id or "")]
    if uncovered_reqs and not allow_partial:
        return "infeasible", None, uncovered_reqs

    active_reqs = [r for r in requirements if eligible_by_req.get(r.id or "")]
    if not active_reqs:
        return "infeasible", None, [r.id or "" for r in requirements]

    # Collect suppliers
    suppliers_meta: Dict[str, NormalizedOffer] = {}
    for req in active_reqs:
        for off in eligible_by_req[req.id or ""]:
            suppliers_meta[off.supplier_domain] = off

    # Variables per offer
    q_vars: Dict[str, cp_model.IntVar] = {}
    z_vars: Dict[str, cp_model.BoolVar] = {}
    tier_vars: Dict[str, List[Tuple[cp_model.BoolVar, int]]] = {}  # offer_id -> [(t_k, price_paise)]
    offer_cost_vars: Dict[str, cp_model.IntVar] = {}
    offer_lookup: Dict[str, NormalizedOffer] = {}

    max_possible_spend = 0

    for req in active_reqs:
        req_id = req.id or ""
        req_offer_units = []
        req_units_bound = 0
        for off in eligible_by_req[req_id]:
            offer_lookup[off.id] = off
            max_packs = _useful_pack_bound(req, off, suppliers_meta[off.supplier_domain], constraints)
            if max_packs < off.moq_packs:
                continue
            _checked_model_bound(max_packs, "Pack bound")
            req_units_bound = _checked_model_bound(req_units_bound + max_packs * off.pack_size, "Item quantity domain")

            q = model.NewIntVar(0, max_packs, f"q_{off.id}")
            z = model.NewBoolVar(f"z_{off.id}")
            q_vars[off.id] = q
            z_vars[off.id] = z

            model.Add(q == 0).OnlyEnforceIf(z.Not())
            model.Add(q >= off.moq_packs).OnlyEnforceIf(z)
            model.Add(q <= max_packs).OnlyEnforceIf(z)

            # Tier pricing or flat pack price
            base_p = effective_pack_price_paise(off, 1, claim_itc=constraints.claim_itc) or 0
            tiers = off.price_tiers
            if tiers:
                # Split at every boundary, covering gaps with the source base
                # price and resolving overlaps with effective_pack_price_paise.
                boundaries = sorted({1, max_packs + 1} | {t.min_packs for t in tiers if t.min_packs <= max_packs}
                    | {t.max_packs + 1 for t in tiers if t.max_packs is not None and t.max_packs < max_packs})
                segments = [(lo, hi - 1, effective_pack_price_paise(off, lo, constraints.claim_itc))
                            for lo, hi in zip(boundaries, boundaries[1:], strict=False)]
                t_list = []
                max_tier_p = max([base_p] + [price for _, _, price in segments if price is not None])
                line_bound = _checked_model_bound(max_packs * max_tier_p, "Tier cost domain")
                line_cost = model.NewIntVar(0, line_bound, f"cost_{off.id}")
                model.Add(line_cost == 0).OnlyEnforceIf(z.Not())

                for idx, (lo, hi, eff_p) in enumerate(segments):
                    t_var = model.NewBoolVar(f"tier_{off.id}_{idx}")
                    model.Add(q >= lo).OnlyEnforceIf(t_var)
                    model.Add(q <= hi).OnlyEnforceIf(t_var)
                    model.Add(line_cost == q * eff_p).OnlyEnforceIf(t_var)
                    t_list.append((t_var, eff_p))
                model.Add(sum(tv for tv, _ in t_list) == z)
                tier_vars[off.id] = t_list
                offer_cost_vars[off.id] = line_cost
                max_possible_spend = _checked_model_bound(max_possible_spend + line_bound, "Aggregate cost domain")
            else:
                line_bound = _checked_model_bound(max_packs * base_p, "Line cost domain")
                line_cost = model.NewIntVar(0, line_bound, f"cost_{off.id}")
                model.Add(line_cost == q * base_p)
                offer_cost_vars[off.id] = line_cost
                max_possible_spend = _checked_model_bound(max_possible_spend + line_bound, "Aggregate cost domain")

            req_offer_units.append(q * off.pack_size)

        if not req_offer_units:
            if not allow_partial:
                return "infeasible", None, [req_id]
            uncovered_reqs.append(req_id)
            continue

        model.Add(sum(req_offer_units) >= req.quantity)

    # Supplier selection, MOV, and conditional shipping threshold constraints
    y_vars: Dict[str, cp_model.BoolVar] = {}
    ship_fee_vars: Dict[str, cp_model.IntVar] = {}
    supplier_subtotal_vars: Dict[str, cp_model.IntVar] = {}

    for dom, rep_off in suppliers_meta.items():
        dom_offer_ids = [
            oid for oid, o in offer_lookup.items() if o.supplier_domain == dom and oid in z_vars
        ]
        if not dom_offer_ids:
            continue

        y = model.NewBoolVar(f"y_{dom}")
        y_vars[dom] = y

        for oid in dom_offer_ids:
            model.Add(z_vars[oid] <= y)
        model.Add(sum(z_vars[oid] for oid in dom_offer_ids) >= y)

        sub_var = model.NewIntVar(0, max_possible_spend, f"sub_{dom}")
        model.Add(sub_var == sum(offer_cost_vars[oid] for oid in dom_offer_ids))
        supplier_subtotal_vars[dom] = sub_var

        if rep_off.mov_paise > 0:
            model.Add(sub_var >= rep_off.mov_paise).OnlyEnforceIf(y)

        base_ship = rep_off.base_shipping_paise or 0
        thresh = rep_off.free_shipping_threshold_paise
        ship_var = model.NewIntVar(0, base_ship, f"ship_{dom}")
        if base_ship == 0:
            model.Add(ship_var == 0)
        elif thresh is None:
            model.Add(ship_var == base_ship).OnlyEnforceIf(y)
            model.Add(ship_var == 0).OnlyEnforceIf(y.Not())
        else:
            f_var = model.NewBoolVar(f"fship_{dom}")
            above_thresh = model.NewBoolVar(f"above_{dom}")
            model.Add(sub_var >= thresh).OnlyEnforceIf(above_thresh)
            model.Add(sub_var < thresh).OnlyEnforceIf(above_thresh.Not())
            model.Add(f_var == 0).OnlyEnforceIf(y.Not())
            model.Add(f_var == 0).OnlyEnforceIf([y, above_thresh])
            model.Add(f_var == 1).OnlyEnforceIf([y, above_thresh.Not()])
            model.Add(ship_var == base_ship * f_var)
        ship_fee_vars[dom] = ship_var
        max_possible_spend = _checked_model_bound(max_possible_spend + base_ship, "Cost and shipping domain")

    if constraints.max_suppliers is not None and y_vars:
        model.Add(sum(y_vars.values()) <= constraints.max_suppliers)

    total_items_cost = model.NewIntVar(0, max_possible_spend, "total_items_cost")
    model.Add(total_items_cost == sum(offer_cost_vars.values()))

    total_shipping_cost = model.NewIntVar(0, max_possible_spend, "total_shipping_cost")
    model.Add(total_shipping_cost == sum(ship_fee_vars.values()))

    total_cost = model.NewIntVar(0, max_possible_spend, "total_cost")
    model.Add(total_cost == total_items_cost + total_shipping_cost)

    if constraints.budget_paise is not None:
        model.Add(total_cost <= constraints.budget_paise)

    # Objective per strategy
    if strategy in {StrategyName.CHEAPEST_COMPLETE, StrategyName.VERIFIED_FIRST}:
        model.Minimize(total_cost)
    elif strategy == StrategyName.SUPPLIER_CONSOLIDATION:
        # Lexicographic preference: minimize supplier count first, then cost
        _checked_model_bound(len(y_vars) * 100_000_000 + max_possible_spend, "Supplier objective domain")
        model.Minimize(sum(y_vars.values()) * 100_000_000 + total_cost)
    elif strategy == StrategyName.FASTEST_VERIFIED:
        delivery_bound = max(366,max((off.estimated_delivery_days or 0) for off in offer_lookup.values()))
        _checked_model_bound(delivery_bound * 1_000_000 + max_possible_spend, "Delivery objective domain")
        max_deliv = model.NewIntVar(0, delivery_bound, "max_deliv")
        for oid, z in z_vars.items():
            days = offer_lookup[oid].estimated_delivery_days
            model.Add(max_deliv >= days).OnlyEnforceIf(z)
        model.Minimize(max_deliv * 1_000_000 + total_cost)
    else:  # BALANCED_PARETO
        w_cost = int(weights.get("cost", 1.0) * 100)
        w_sup = int(weights.get("suppliers", 15000.0) * 100)
        w_ev = int(weights.get("evidence", 25000.0) * 100)
        w_speed = int(weights.get("speed", 5000.0) * 100)
        if not any((w_cost,w_sup,w_ev,w_speed)):
            raise OptimisationInputError("Priority weights are too small for the integer objective. Set at least one priority to 0.01 or greater.")
        # Unknown delivery is explicitly penalised, never treated as instant delivery.
        delivery_bound = max(366, max((o.estimated_delivery_days or 366) for o in offer_lookup.values()))
        _checked_model_bound(max_possible_spend * w_cost + len(y_vars) * w_sup
            + len(z_vars) * w_ev + delivery_bound * w_speed, "Balanced objective domain")
        max_delivery = model.NewIntVar(0, delivery_bound, "balanced_max_delivery")
        ev_penalties = []
        for oid, z in z_vars.items():
            days = offer_lookup[oid].estimated_delivery_days
            model.Add(max_delivery >= (days if days is not None else delivery_bound)).OnlyEnforceIf(z)
            verified, _ = has_verified_critical_evidence(offer_lookup[oid])
            if not verified:
                ev_penalties.append(z * w_ev)
        model.Minimize(total_cost * w_cost + sum(y_vars.values()) * w_sup + sum(ev_penalties) + max_delivery * w_speed)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = timeout_s
    solver.parameters.num_search_workers = 4
    status = solver.Solve(model)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        if status == cp_model.MODEL_INVALID:
            raise OptimisationInputError("The optimisation model exceeds supported integer limits. Review quantities, prices and priorities.")
        if status == cp_model.UNKNOWN:
            return "timeout", None, uncovered_reqs
        return "infeasible", None, uncovered_reqs

    status_str = "optimal" if status == cp_model.OPTIMAL else "feasible"

    # Extract plan
    line_items: List[PlanLineAllocation] = []
    supplier_lines: Dict[str, List[PlanLineAllocation]] = defaultdict(list)
    confirmed_fields = 0
    required_fields = 0
    unverified_flags: List[str] = []
    max_days: Optional[int] = None
    all_delivery_verified = True
    excess_waste_paise = 0

    for req in active_reqs:
        req_id = req.id or ""
        if req_id in uncovered_reqs:
            continue
        for off in eligible_by_req[req_id]:
            if off.id not in q_vars:
                continue
            packs = solver.Value(q_vars[off.id])
            if packs <= 0:
                continue
            verified, warns = has_verified_critical_evidence(off)
            confirmed, required, _ = critical_evidence_coverage(off)
            confirmed_fields += confirmed
            required_fields += required
            if off.available_stock_packs is None:
                warns = [*warns, "Stock quantity not confirmed"]
            for w in warns:
                flag = f"{off.supplier_domain}: {w}"
                if flag not in unverified_flags:
                    unverified_flags.append(flag)

            units_rec = packs * off.pack_size
            excess = max(0, units_rec - req.quantity)
            line_sub = solver.Value(offer_cost_vars[off.id])
            eff_pack_p = line_sub // packs if packs else 0
            excess_waste = int((Decimal(excess) * Decimal(eff_pack_p) / Decimal(off.pack_size))
                               .quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            excess_waste_paise += excess_waste

            if off.estimated_delivery_days is not None and has_verified_field_evidence(off, "delivery_estimate"):
                max_days = max(max_days or 0, off.estimated_delivery_days)
            else:
                all_delivery_verified = False

            alloc = PlanLineAllocation(
                requirement_id=req_id,
                item_name=req.item_name,
                required_quantity=req.quantity,
                required_unit=req.unit,
                offer_id=off.id,
                supplier_domain=off.supplier_domain,
                supplier_name=off.supplier_name,
                offer_title=off.raw_title,
                offer_url=off.offer_url,
                packs_to_buy=packs,
                pack_size=off.pack_size,
                units_received=units_rec,
                excess_units=excess,
                effective_pack_price_paise=eff_pack_p,
                line_subtotal_paise=line_sub,
                excess_waste_paise=excess_waste,
                evidence_warnings=warns,
            )
            line_items.append(alloc)
            supplier_lines[off.supplier_domain].append(alloc)

    sup_summaries: List[SupplierOrderSummary] = []
    for dom, lines in supplier_lines.items():
        sub = sum(l.line_subtotal_paise for l in lines)
        ship = solver.Value(ship_fee_vars[dom]) if dom in ship_fee_vars else 0
        rep_off = suppliers_meta[dom]
        ship_unknown = rep_off.base_shipping_paise is None
        sup_summaries.append(
            SupplierOrderSummary(
                supplier_domain=dom,
                supplier_name=rep_off.supplier_name,
                items_subtotal_paise=sub,
                shipping_paise=None if ship_unknown else ship,
                shipping_unknown=ship_unknown,
                supplier_total_paise=sub + ship,
                item_count=len(lines),
            )
        )

    tot_cost_val = solver.Value(total_cost)
    tot_items_val = solver.Value(total_items_cost)
    tot_ship_val = solver.Value(total_shipping_cost)

    explanation = (
        f"{STRATEGY_LABELS[strategy]}: {paise_to_inr_str(tot_cost_val)} across "
        f"{len(sup_summaries)} supplier(s) (items {paise_to_inr_str(tot_items_val)}, "
        f"known shipping {paise_to_inr_str(tot_ship_val)})."
    )
    if uncovered_reqs:
        explanation += f" Partial solution: {len(uncovered_reqs)} item(s) lack eligible verified offers."

    plan = PurchasingPlan(
        id=str(uuid.uuid4()),
        strategy_name=strategy,
        label="Partial sourcing plan" if uncovered_reqs else STRATEGY_LABELS[strategy],
        is_recommended=False,
        is_partial=bool(uncovered_reqs),
        decision_readiness="incomplete" if uncovered_reqs else "needs_verification" if unverified_flags else "ready",
        evidence_confirmed_fields=confirmed_fields,
        evidence_required_fields=required_fields,
        uncovered_requirement_ids=uncovered_reqs,
        total_known_cost_paise=tot_cost_val,
        total_items_cost_paise=tot_items_val,
        total_shipping_paise=tot_ship_val,
        excess_pack_waste_paise=excess_waste_paise,
        supplier_count=len(sup_summaries),
        max_verified_delivery_days=max_days if all_delivery_verified else None,
        evidence_confirmed_ratio=f"{confirmed_fields}/{required_fields}",
        unverified_charge_flags=unverified_flags,
        line_items=line_items,
        supplier_summaries=sup_summaries,
        explanation_summary=explanation,
    )
    return status_str, plan, uncovered_reqs


def _diagnose_infeasibility(
    requirements: List[RequirementSpec],
    offers_by_req: Dict[str, List[NormalizedOffer]],
    matches_by_offer: Dict[str, ProductMatchResult],
    constraints: ProjectConstraints,
) -> Dict[str, Any]:
    """Identify which hard constraints prevent a feasible complete solution."""
    reasons = []
    relaxations = []

    # 1. Check item-level coverage
    missing_items = []
    for req in requirements:
        req_id = req.id or ""
        valid = [
            o
            for o in offers_by_req.get(req_id, [])
            if o.unit_pack_price_paise is not None
            and o.stock_status != StockStatus.OUT_OF_STOCK
            and (o.supplier_domain not in constraints.excluded_supplier_domains)
            and matches_by_offer.get(o.id)
            and matches_by_offer[o.id].match_status
            in {MatchStatus.EXACT_MATCH, MatchStatus.SPEC_EQUIVALENT}
        ]
        if not valid:
            missing_items.append(req.item_name)
    if missing_items:
        reasons.append(
            f"No eligible verified offers found for: {', '.join(missing_items)}."
        )
        relaxations.append("Approve potential alternatives or run targeted supplier discovery.")

    if constraints.delivery_deadline_days is not None:
        unconfirmed_delivery = [req.item_name for req in requirements if not any(
            offer.estimated_delivery_days is not None
            and offer.estimated_delivery_days <= constraints.delivery_deadline_days
            and has_verified_field_evidence(offer, "delivery_estimate")
            for offer in offers_by_req.get(req.id or "", [])
        )]
        if unconfirmed_delivery:
            reasons.append(f"No fresh delivery evidence meets the {constraints.delivery_deadline_days}-day hard deadline for: {', '.join(unconfirmed_delivery)}.")
            relaxations.append("Obtain a supplier-confirmed delivery estimate or explicitly change the saved deadline.")

    # 2. Try relaxing budget
    if constraints.budget_paise is not None and not missing_items:
        no_budget = constraints.model_copy(update={"budget_paise": None})
        st, p_no_budget, _ = _solve_single_strategy(
            StrategyName.CHEAPEST_COMPLETE,
            requirements,
            offers_by_req,
            matches_by_offer,
            no_budget,
        )
        if p_no_budget is not None:
            gap = p_no_budget.total_known_cost_paise - constraints.budget_paise
            reasons.append(
                f"Budget cap {paise_to_inr_str(constraints.budget_paise)} is below minimum feasible cost "
                f"{paise_to_inr_str(p_no_budget.total_known_cost_paise)} (shortfall: {paise_to_inr_str(gap)})."
            )
            relaxations.append(
                f"Increase budget to at least {paise_to_inr_str(p_no_budget.total_known_cost_paise)}."
            )

    # 3. Try relaxing max_suppliers
    if constraints.max_suppliers is not None and not missing_items:
        more_sup = constraints.model_copy(update={"max_suppliers": None})
        st, p_more_sup, _ = _solve_single_strategy(
            StrategyName.CHEAPEST_COMPLETE,
            requirements,
            offers_by_req,
            matches_by_offer,
            more_sup,
        )
        if p_more_sup is not None:
            reasons.append(
                f"Max supplier limit ({constraints.max_suppliers}) prevents fulfilling all items within constraints."
            )
            relaxations.append(
                f"Allow up to {p_more_sup.supplier_count} suppliers (total {paise_to_inr_str(p_more_sup.total_known_cost_paise)})."
            )

    if not reasons:
        reasons.append(
            "Combined constraints (stock availability, GST requirement, max suppliers, or deadline) leave no feasible solution."
        )

    return {"reasons": reasons, "suggested_relaxations": relaxations}


def rebalance_procurement(
    previous: OptimisationResponse,
    requirements: List[RequirementSpec],
    offers_by_req: Dict[str, List[NormalizedOffer]],
    matches_by_offer: Dict[str, ProductMatchResult],
    constraints: ProjectConstraints,
    weights: Dict[str, float],
) -> OptimisationResponse:
    """Refresh only Balanced for interactive priorities, retaining comparison strategies.

    A bounded solve may time out; never substitute an old Balanced result for new weights.
    Hard constraints are identical to the full solver and are never relaxed here.
    """
    t0 = time.perf_counter()
    status, balanced, _ = _solve_single_strategy(
        StrategyName.BALANCED_PARETO, requirements, offers_by_req, matches_by_offer,
        constraints, weights=weights, timeout_s=0.45,
    )
    plans = [p.model_copy(update={"is_recommended": False}) for p in previous.plans
             if p.strategy_name != StrategyName.BALANCED_PARETO]
    if balanced:
        balanced.is_recommended = True
        plans.append(balanced)
    return previous.model_copy(update={
        "optimisation_run_id": str(uuid.uuid4()), "plans": plans,
        "solver_status": status, "duration_ms": int((time.perf_counter() - t0) * 1000),
        "applied_weights": OptimisationWeights.model_validate(weights),
        "quantity_normalisation_version": 1,
    })


def optimise_procurement(
    project_id: str,
    requirements: List[RequirementSpec],
    offers_by_req: Dict[str, List[NormalizedOffer]],
    matches_by_offer: Dict[str, ProductMatchResult],
    constraints: ProjectConstraints,
    weights: Optional[Dict[str, float]] = None,
    allow_partial: bool = True,
    timeout_s: float = 10.0,
) -> OptimisationResponse:
    """Run multi-strategy CP-SAT optimisation + baseline comparison + infeasibility diagnosis."""
    t0 = time.perf_counter()
    _validate_solver_inputs(requirements, offers_by_req, constraints, weights)
    offers_by_req, matches_by_offer = prepare_quantity_inputs(requirements, offers_by_req, matches_by_offer)

    naive_baseline = compute_naive_baseline(
        requirements, offers_by_req, matches_by_offer, claim_itc=constraints.claim_itc
    )

    strategies = [
        StrategyName.CHEAPEST_COMPLETE,
        StrategyName.SUPPLIER_CONSOLIDATION,
        StrategyName.VERIFIED_FIRST,
        StrategyName.FASTEST_VERIFIED,
        StrategyName.BALANCED_PARETO,
    ]

    plans: List[PurchasingPlan] = []
    seen_signatures = set()
    overall_status = "infeasible"

    for strat in strategies:
        st, plan, _ = _solve_single_strategy(
            strat,
            requirements,
            offers_by_req,
            matches_by_offer,
            constraints,
            weights=weights,
            timeout_s=min(timeout_s / len(strategies) + 1.0, 5.0),
            allow_partial=False,
        )
        if plan is not None:
            if st == "optimal" and overall_status != "optimal":
                overall_status = "optimal"
            elif overall_status == "infeasible":
                overall_status = st
            sig = tuple((l.requirement_id, l.offer_id, l.packs_to_buy) for l in plan.line_items)
            # Keep distinct plans, or always keep balanced/cheapest/verified_first labels if distinct strategy
            if sig not in seen_signatures or strat in {
                StrategyName.CHEAPEST_COMPLETE,
                StrategyName.SUPPLIER_CONSOLIDATION,
                StrategyName.VERIFIED_FIRST,
                StrategyName.BALANCED_PARETO,
            }:
                seen_signatures.add(sig)
                plans.append(plan)

    diagnosis = None
    if not plans:
        diagnosis = _diagnose_infeasibility(
            requirements, offers_by_req, matches_by_offer, constraints
        )
        if allow_partial:
            # Generate best conditional partial plan without strict budget/max-supplier failure
            relaxed = constraints.model_copy(update={"budget_paise": None})
            st_p, partial_plan, _ = _solve_single_strategy(
                StrategyName.CHEAPEST_COMPLETE,
                requirements,
                offers_by_req,
                matches_by_offer,
                relaxed,
                timeout_s=3.0,
                allow_partial=True,
            )
            if partial_plan is not None:
                shortfall = max(0, partial_plan.total_known_cost_paise - (constraints.budget_paise or partial_plan.total_known_cost_paise))
                if shortfall:
                    partial_plan.label = "Over-budget comparison"
                    partial_plan.is_partial = True
                    partial_plan.relaxed_constraints = ["budget_paise"]
                    partial_plan.budget_shortfall_paise = shortfall
                    partial_plan.decision_readiness = "over_budget"
                    warning = f"Budget exception: {paise_to_inr_str(shortfall)} above the saved budget; explicit exception approval required."
                    partial_plan.unverified_charge_flags.append(warning)
                    partial_plan.explanation_summary += " " + warning
                plans.append(partial_plan)
                overall_status = "partial"

    # Mark recommended plan (prefer Balanced or Cheapest Complete non-partial)
    if plans:
        non_partial = [p for p in plans if not p.is_partial]
        pool = [p for p in non_partial if p.decision_readiness not in {"over_budget", "incomplete"}]
        recommended = next(
            (p for p in pool if p.strategy_name == StrategyName.BALANCED_PARETO),
            min(pool, key=lambda p: (p.total_known_cost_paise, p.supplier_count)) if pool else None,
        )
        if recommended:
            recommended.is_recommended = True

    duration_ms = int((time.perf_counter() - t0) * 1000)

    return OptimisationResponse(
        quantity_normalisation_version=1,
        optimisation_run_id=str(uuid.uuid4()),
        project_id=project_id,
        solver_status=overall_status,  # type: ignore[arg-type]
        duration_ms=duration_ms,
        applied_weights=OptimisationWeights.model_validate(weights or {}),
        naive_baseline_paise=naive_baseline["total_paise"] if naive_baseline else None,
        naive_baseline_details=naive_baseline,
        plans=plans,
        infeasibility_diagnosis=diagnosis,
    )

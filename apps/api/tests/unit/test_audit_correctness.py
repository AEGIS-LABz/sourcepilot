"""Regression cases for audited money, quantity and evidence failures."""
from datetime import datetime, timedelta, timezone

import pytest

from app.matching.equivalence import evaluate_product_match
from app.normalisation.landed_cost import effective_pack_price_paise, has_verified_critical_evidence, normalise_offer_pricing
from app.optimiser.solver import OptimisationInputError, _solve_single_strategy, optimise_procurement
from app.schemas import EvidenceStatus, FieldEvidence, NormalizedOffer, PriceTier, ProjectConstraints, RequirementSpec, StockStatus, StrategyName


def candidate(**changes):
    now = datetime.now(timezone.utc)
    offer = NormalizedOffer(id="offer", requirement_id="req", supplier_domain="supplier.example", supplier_name="Supplier",
        offer_url="https://supplier.example/product", raw_title="HC-SR04 Sensor", unit_pack_price_paise=10000,
        tax_inclusive=True, gst_rate_bps=1800, base_shipping_paise=0, gst_invoice_supported=True,
        stock_status=StockStatus.IN_STOCK, available_stock_packs=100, estimated_delivery_days=2,
        retrieved_at=now, evidence=[FieldEvidence(field_name=field, extracted_value="observed value",
            supporting_snippet="Published source observation", source_url="https://supplier.example/product",
            source_domain="supplier.example", extraction_method="json_ld", verification_status=EvidenceStatus.CONFIRMED,
            retrieved_at=now) for field in ["price", "stock", "specifications", "shipping", "gst", "delivery_estimate"]])
    return offer.model_copy(deep=True, update=changes)


def solve(offer, **constraints):
    req = RequirementSpec(id="req", item_name="HC-SR04 Sensor", quantity=1)
    return optimise_procurement("p", [req], {req.id: [offer]}, {offer.id: evaluate_product_match(req, offer)}, ProjectConstraints(**constraints))


@pytest.mark.parametrize("tax_inclusive,expected", [(False,11800),(True,10000),(None,10000)])
def test_tiers_are_idempotent_and_solver_uses_one_tax_split(tax_inclusive, expected):
    offer = candidate(tax_inclusive=tax_inclusive, price_tiers=[PriceTier(min_packs=1, unit_pack_price_paise=10000)])
    once = normalise_offer_pricing(offer)
    twice = normalise_offer_pricing(once)
    assert once == twice
    assert effective_pack_price_paise(twice, 1) == expected
    assert solve(once).plans[0].total_known_cost_paise == expected


def test_bulk_discount_beyond_demand_bound_matches_exhaustive_oracle():
    offer = candidate(price_tiers=[PriceTier(min_packs=1,max_packs=9,unit_pack_price_paise=10000),
        PriceTier(min_packs=10,unit_pack_price_paise=500)])
    plan = solve(offer).plans[0]
    oracle = min(q * (10000 if q < 10 else 500) for q in range(1,101))
    assert plan.total_known_cost_paise == oracle == 5000
    assert plan.line_items[0].packs_to_buy == 10


@pytest.mark.parametrize("stock", [100,None])
@pytest.mark.parametrize("policy", ["mov", "shipping"])
def test_overbuy_for_supplier_thresholds_is_considered(stock, policy):
    kwargs = {"available_stock_packs":stock, "unit_pack_price_paise":1000}
    kwargs.update({"mov_paise":10000} if policy=="mov" else {"base_shipping_paise":15000,"free_shipping_threshold_paise":10000})
    plan = solve(candidate(**kwargs)).plans[0]
    assert plan.total_known_cost_paise == 10000
    assert plan.line_items[0].packs_to_buy == 10


def test_tier_gaps_use_base_price_and_zero_price_stays_zero():
    offer=candidate(price_tiers=[PriceTier(min_packs=10,unit_pack_price_paise=2000)])
    # One base-priced pack beats the first discounted bundle.
    assert solve(offer).plans[0].total_known_cost_paise == 10000
    free=candidate(price_tiers=[PriceTier(min_packs=1,unit_pack_price_paise=0)])
    assert solve(free).plans[0].total_known_cost_paise == 0


def test_verified_requires_fresh_provenance_for_every_critical_field():
    assert has_verified_critical_evidence(candidate())[0]
    assert not has_verified_critical_evidence(candidate(evidence=[]))[0]
    for field in ["price","stock","specifications","shipping","gst"]:
        offer=candidate()
        offer.evidence=[ev for ev in offer.evidence if ev.field_name!=field]
        assert not has_verified_critical_evidence(offer)[0], field
    for status in [EvidenceStatus.OUTDATED,EvidenceStatus.CONFLICTING,EvidenceStatus.ESTIMATED,EvidenceStatus.UNKNOWN]:
        offer=candidate()
        offer.evidence[0].verification_status=status
        assert not has_verified_critical_evidence(offer)[0]
    old=candidate()
    old.evidence[0].retrieved_at=datetime.now(timezone.utc)-timedelta(hours=7)
    assert not has_verified_critical_evidence(old)[0]
    demo=candidate()
    for ev in demo.evidence: ev.extraction_method="demo_snapshot"
    assert not has_verified_critical_evidence(demo)[0]


def test_fastest_verified_requires_stock_and_delivery_evidence():
    req=RequirementSpec(id="req",item_name="HC-SR04 Sensor",quantity=1)
    for offer in [candidate(stock_status=StockStatus.UNKNOWN), candidate(evidence=[ev for ev in candidate().evidence if ev.field_name!="delivery_estimate"])]:
        status,plan,_ = _solve_single_strategy(StrategyName.FASTEST_VERIFIED,[req],{req.id:[offer]},
            {offer.id:evaluate_product_match(req,offer)},ProjectConstraints())
        assert status=="infeasible" and plan is None


def test_budget_relaxation_is_explicit_on_plan_not_ready_for_approval():
    result=solve(candidate(), budget_paise=5000)
    assert result.solver_status=="partial"
    plan=result.plans[0]
    assert plan.is_partial
    assert plan.decision_readiness=="over_budget"
    assert plan.budget_shortfall_paise==5000
    assert "budget_paise" in plan.relaxed_constraints


def test_evidence_coverage_counts_fields_not_only_whole_offers():
    offer=candidate()
    offer.evidence=[ev for ev in offer.evidence if ev.field_name!="shipping"]
    plan=solve(offer).plans[0]
    assert plan.evidence_confirmed_ratio=="4/5"
    assert plan.evidence_confirmed_fields==4 and plan.evidence_required_fields==5
    assert plan.decision_readiness=="needs_verification"


def test_overbuy_can_be_disabled_explicitly():
    offer=candidate(price_tiers=[PriceTier(min_packs=1,max_packs=9,unit_pack_price_paise=10000),
        PriceTier(min_packs=10,unit_pack_price_paise=500)])
    result=solve(offer,allow_cost_saving_overbuy=False)
    assert result.plans[0].total_known_cost_paise==10000
    assert result.plans[0].line_items[0].packs_to_buy==1


def test_legacy_exclusive_tax_tiers_require_new_research():
    legacy=candidate(tax_inclusive=False,gross_unit_pack_price_paise=11800,
        price_tiers=[PriceTier(min_packs=1,unit_pack_price_paise=11800)])
    normalised=normalise_offer_pricing(legacy)
    assert normalised.pricing_requires_refresh
    assert not solve(legacy).plans


@pytest.mark.parametrize("tax_inclusive,gst_rate,expected_gross,expected_itc",[
    (True,1800,10000,8475),(False,1800,11800,10000),(None,1800,10000,10000),(True,None,10000,10000)])
def test_tier_cash_and_itc_are_stable_across_normalisation(tax_inclusive,gst_rate,expected_gross,expected_itc):
    offer=candidate(tax_inclusive=tax_inclusive,gst_rate_bps=gst_rate,
        price_tiers=[PriceTier(min_packs=1,unit_pack_price_paise=10000)])
    once=normalise_offer_pricing(offer)
    twice=normalise_offer_pricing(once)
    assert effective_pack_price_paise(twice,1)==expected_gross
    assert effective_pack_price_paise(twice,1,claim_itc=True)==expected_itc


def test_new_conflict_cannot_be_hidden_by_an_older_positive_record():
    offer=candidate()
    conflicting=offer.evidence[0].model_copy(deep=True,update={"verification_status":EvidenceStatus.CONFLICTING})
    offer.evidence.append(conflicting)
    assert not has_verified_critical_evidence(offer)[0]


@pytest.mark.parametrize("shipping,mov",[(0,0),(4000,0),(0,10000),(4000,10000)])
def test_two_supplier_tiers_and_thresholds_match_complete_small_oracle(shipping,mov):
    offer=candidate(price_tiers=[PriceTier(min_packs=1,max_packs=9,unit_pack_price_paise=2000),
        PriceTier(min_packs=10,unit_pack_price_paise=500)],base_shipping_paise=shipping,
        free_shipping_threshold_paise=10000,mov_paise=mov,available_stock_packs=15)
    req=RequirementSpec(id="audit-req",item_name=offer.raw_title,quantity=3)
    other=offer.model_copy(deep=True,update={"id":"other","supplier_domain":"other.example.com",
        "supplier_name":"other", "price_tiers":[],"unit_pack_price_paise":1500,"base_shipping_paise":1000,
        "free_shipping_threshold_paise":None,"mov_paise":0,"available_stock_packs":5})
    result=optimise_procurement("audit",[req],{req.id:[offer,other]},
        {off.id:evaluate_product_match(req,off) for off in [offer,other]},ProjectConstraints())
    def cost(a,b):
        subtotal=a*(2000 if a<10 else 500)
        if a and subtotal<mov:return None
        return subtotal+(shipping if a and subtotal<10000 else 0)+b*1500+(1000 if b else 0)
    costs=[cost(a,b) for a in range(16) for b in range(6) if a+b>=3]
    assert result.plans[0].total_known_cost_paise==min(value for value in costs if value is not None)


@pytest.mark.parametrize("days,delivery_evidence",[(None,"fresh"),(2,"missing"),(2,"stale"),(4,"fresh")])
def test_hard_delivery_deadline_rejects_unknown_stale_or_late_estimates(days,delivery_evidence):
    offer=candidate(estimated_delivery_days=days)
    if delivery_evidence=="missing":
        offer.evidence=[ev for ev in offer.evidence if ev.field_name!="delivery_estimate"]
    if delivery_evidence=="stale":
        for ev in offer.evidence:
            if ev.field_name=="delivery_estimate":
                ev.retrieved_at=datetime.now(timezone.utc)-timedelta(hours=7)
    assert not solve(offer,delivery_deadline_days=3).plans


def test_hard_delivery_deadline_accepts_only_a_fresh_supported_estimate():
    plan=solve(candidate(estimated_delivery_days=2),delivery_deadline_days=3).plans[0]
    assert plan.max_verified_delivery_days==2


def test_extreme_domain_values_are_rejected_before_decimal_or_cpsat_overflow():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        RequirementSpec(id="r",item_name="Sensor",quantity=10**30)
    with pytest.raises(ValidationError):
        candidate().__class__.model_validate({**candidate().model_dump(),"available_stock_packs":-1})
    # Imported/copy-updated models must be checked again before financial math.
    with pytest.raises(OptimisationInputError):
        solve(candidate(unit_pack_price_paise=10**30))


def test_weighted_objective_overflow_is_explicit_and_does_not_silently_cap_money():
    offer=candidate(unit_pack_price_paise=10**12,available_stock_packs=1000000)
    req=RequirementSpec(id="req",item_name=offer.raw_title,quantity=1000000)
    with pytest.raises(OptimisationInputError,match="safe integer"):
        _solve_single_strategy(StrategyName.BALANCED_PARETO,[req],{req.id:[offer]},
            {offer.id:evaluate_product_match(req,offer)},ProjectConstraints())

"""Objective overrides must influence choices without changing eligibility or money."""
from datetime import datetime, timezone

from app.matching.equivalence import evaluate_product_match
from app.optimiser.solver import optimise_procurement
from app.schemas import EvidenceStatus, FieldEvidence, NormalizedOffer, ProjectConstraints, RequirementSpec, StockStatus


def test_delivery_weight_changes_balanced_choice_and_unknown_is_not_fast():
    req = RequirementSpec(id="r", item_name="HC-SR04 Sensor", quantity=1)
    def offer(oid, price, days):
        return NormalizedOffer(
            id=oid, requirement_id="r", supplier_domain=f"{oid}.example.com", supplier_name=oid,
            offer_url=f"https://{oid}.example.com/sensor", raw_title=req.item_name,
            unit_pack_price_paise=price, tax_inclusive=True, base_shipping_paise=0,
            stock_status=StockStatus.IN_STOCK, available_stock_packs=10,
            gst_invoice_supported=True, estimated_delivery_days=days,
            retrieved_at=datetime.now(timezone.utc),
        )
    offers = [offer("slow", 10000, 10), offer("fast", 12000, 1), offer("unknown", 9000, None)]
    matches = {o.id: evaluate_product_match(req, o) for o in offers}
    def balanced(speed):
        result = optimise_procurement("p", [req], {"r": offers}, matches, ProjectConstraints(),
            weights={"cost": 1, "suppliers": 0, "evidence": 0, "speed": speed})
        return next(p for p in result.plans if p.strategy_name == "balanced_pareto")
    assert balanced(0).line_items[0].offer_id == "unknown"
    fast = balanced(10000)
    assert fast.line_items[0].offer_id == "fast"
    assert fast.total_known_cost_paise == 12000


def test_supplier_and_evidence_priorities_choose_different_eligible_plans():
    reqs = [RequirementSpec(id=str(i), item_name="HC-SR04 Sensor", quantity=1) for i in range(2)]
    offers = {}
    for req in reqs:
        common = dict(requirement_id=req.id, raw_title=req.item_name, tax_inclusive=True,
            base_shipping_paise=0, available_stock_packs=10, gst_invoice_supported=True,
            retrieved_at=datetime.now(timezone.utc))
        offers[req.id] = [
            NormalizedOffer(**common, id=f"cheap{req.id}", supplier_domain=f"cheap{req.id}.com", supplier_name="Cheap",
                offer_url="https://example.com/cheap", unit_pack_price_paise=10000, stock_status=StockStatus.UNKNOWN),
            NormalizedOffer(**common, id=f"verified{req.id}", supplier_domain="common.com", supplier_name="Verified",
                offer_url="https://example.com/verified", unit_pack_price_paise=12000, stock_status=StockStatus.IN_STOCK),
        ]
    matches = {o.id: evaluate_product_match(req, o) for req in reqs for o in offers[req.id]}
    for candidates in offers.values():
        for off in candidates:
            off.evidence = [FieldEvidence(field_name=field, extracted_value=str(value),
                source_url=off.offer_url, source_domain=off.supplier_domain,
                extraction_method="json_ld", verification_status=EvidenceStatus.CONFIRMED,
                retrieved_at=off.retrieved_at) for field, value in [
                    ("price",off.unit_pack_price_paise), ("stock",off.stock_status.value),
                    ("specifications",off.raw_title), ("shipping",off.base_shipping_paise), ("gst","inclusive")]]
    def solve(suppliers, evidence):
        result = optimise_procurement("p", reqs, offers, matches, ProjectConstraints(),
            weights={"cost": 1, "suppliers": suppliers, "evidence": evidence, "speed": 0})
        return next(p for p in result.plans if p.strategy_name == "balanced_pareto")
    assert solve(0, 0).supplier_count == 2
    assert solve(10000, 0).supplier_count == 1
    verified = solve(0, 10000)
    assert all(line.offer_id.startswith("verified") for line in verified.line_items)

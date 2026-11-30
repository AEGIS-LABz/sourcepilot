"""Final audit regressions for imported quantities, tax assumptions and scenario prices."""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.agents.llm_adapter import LLMAdapter
from app.main import app
from app.matching.equivalence import evaluate_product_match
from app.quotation.auditor import parse_and_audit_quotation, enrich_quotation_with_market_benchmarks
from app.rescue import engine
from app.schemas import NormalizedOffer, OptimisationResponse, PriceTier, ProjectConstraints, QuoteAuditClass, RequirementSpec, RescuePerturbation


@pytest.mark.parametrize("quantity", ["-2", "1.5", "unknown", "", "0"])
def test_invalid_csv_quantities_never_become_one_or_silently_round(quantity):
    with TestClient(app) as client:
        result = client.post("/api/v1/projects/extract-requirements", files={
            "file": ("bom.csv", f"item,quantity\nHC-SR04,{quantity}".encode(), "text/csv")})
    assert result.status_code == 422


def test_whole_decimal_csv_quantity_is_preserved():
    items = LLMAdapter()._parse_csv_bom(b"item,quantity\nHC-SR04,2.0")
    assert items[0].quantity == 2


def offer(**changes):
    return NormalizedOffer(id="offer", requirement_id="req", raw_title="HC-SR04",
        supplier_name="Supplier", supplier_domain="supplier.example", offer_url="https://supplier.example/product",
        unit_pack_price_paise=10001, tax_inclusive=True, gst_rate_bps=1800,
        retrieved_at=datetime.now(timezone.utc), **changes)


@pytest.mark.asyncio
async def test_rescue_reprices_tiers_and_rounds_half_paise_without_changing_original(monkeypatch):
    requirement = RequirementSpec(id="req", item_name="HC-SR04", quantity=1)
    original = offer(price_tiers=[PriceTier(min_packs=2, unit_pack_price_paise=8001)])
    captured = {}
    def solve(**kwargs):
        captured.update(kwargs)
        return OptimisationResponse(optimisation_run_id="run", project_id="project", solver_status="infeasible", duration_ms=0, plans=[])
    monkeypatch.setattr(engine, "optimise_procurement", solve)
    await engine.run_procurement_rescue("project", [requirement], {"req":[original]},
        {"offer":evaluate_product_match(requirement, original)}, ProjectConstraints(), None,
        RescuePerturbation(price_multipliers={"supplier.example":1.5}))
    revised = captured["offers_by_req"]["req"][0]
    assert revised.unit_pack_price_paise == revised.gross_unit_pack_price_paise == 15002
    assert revised.price_tiers[0].unit_pack_price_paise == revised.price_tiers[0].gross_unit_pack_price_paise == 12002
    assert original.unit_pack_price_paise == 10001
    assert original.price_tiers[0].unit_pack_price_paise == 8001


def test_unknown_quotation_tax_is_not_replaced_with_an_assumed_eighteen_percent():
    report, requirements = parse_and_audit_quotation("project", "1 | HC-SR04 | 1 | 100 | 100", LLMAdapter())
    requirement = requirements[0]
    market = offer(pack_size=2).model_copy(update={"requirement_id":requirement.id})
    result = enrich_quotation_with_market_benchmarks(report, requirements, {requirement.id:[market]},
        {market.id:evaluate_product_match(requirement, market)})
    line = result.lines[0]
    assert line.market_benchmark_paise == 5001  # 10001 / 2, using ROUND_HALF_UP.
    assert line.audit_classification == QuoteAuditClass.REQUIRES_CLARIFICATION
    assert "no tax rate has been assumed" in line.audit_notes
    assert "potential variance" not in line.audit_notes

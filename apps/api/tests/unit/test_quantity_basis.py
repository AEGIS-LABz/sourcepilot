from datetime import UTC, datetime

import pytest
from app.matching.equivalence import (
    evaluate_product_match,
    extract_attributes_from_text,
)
from app.normalisation.quantities import normalise_offer_quantity
from app.optimiser.solver import optimise_procurement
from app.schemas import (
    MatchStatus,
    NormalizedOffer,
    ProjectConstraints,
    RequirementSpec,
)


def offer(title, price, oid="o", pack=1):
    return NormalizedOffer(id=oid, requirement_id="r", supplier_domain="supplier.example",
        supplier_name="Supplier", offer_url="https://supplier.example/product", raw_title=title,
        pack_size=pack, unit_pack_price_paise=price, tax_inclusive=True,
        stock_status="in_stock", base_shipping_paise=0, gst_invoice_supported=True,
        retrieved_at=datetime.now(UTC))


@pytest.mark.parametrize("title,unit,size", [
    ("Solder Wire 60/40 1.00mm 50gm", "grams", 50),
    ("Solder Wire 60/40 500gm", "g", 500),
    ("Solder Wire 1kg", "grams", 1000),
    ("MX 22 AWG Stranded Wire 50 Meter", "meters", 50),
    ("Heat Shrink Tube 5mm 25 Meters", "meters", 25),
    ("Heat Shrink Tube 5mm 1m", "cm", 100),
])
def test_explicit_sold_measure_is_in_requirement_units(title, unit, size):
    req = RequirementSpec(id="r", item_name=title, quantity=500, unit=unit)
    normal = normalise_offer_quantity(req, offer(title, 36900))
    assert normal.pack_size == size and normal.quantity_error is None
    assert normalise_offer_quantity(req, normal) == normal


def test_mx_model_prefix_is_not_a_pack_count():
    assert "pack_size" not in extract_attributes_from_text("MX 22 AWG Speaker Cable, 50 Meter")
    assert extract_attributes_from_text("ESP32 pack of 5")['pack_size'] == 5


def test_500_grams_buys_one_500g_spool_and_keeps_price_per_spool():
    req = RequirementSpec(id="r", item_name="Solder Wire 60/40", quantity=500, unit="grams", hard_specs={"alloy_ratio":"60/40"})
    small = offer("Solder Wire 60/40 50gm", 36900, "small")
    large = offer("Solder Wire 60/40 500gm", 347300, "large")
    offers = {"r":[small,large]}
    matches = {o.id:evaluate_product_match(req,o) for o in offers['r']}
    result = optimise_procurement("test", [req], offers, matches, ProjectConstraints(budget_paise=800000))
    line = result.plans[0].line_items[0]
    assert (line.offer_id,line.packs_to_buy,line.pack_size,line.required_unit) == ("large",1,500,"grams")
    assert result.plans[0].total_known_cost_paise == 347300
    assert small.pack_size == 1 and small.unit_pack_price_paise == 36900


@pytest.mark.parametrize("title,unit", [("Solder Wire 60/40", "grams"), ("Heat Shrink Tube 5mm", "meters"), ("Wire 0.5m", "meters"), ("Solder pack of 5 100g", "grams")])
def test_unknown_or_ambiguous_quantity_cannot_enter_solver(title, unit):
    req=RequirementSpec(id="r", item_name=title, quantity=500, unit=unit)
    off=offer(title,100)
    assert normalise_offer_quantity(req,off).quantity_error
    match=evaluate_product_match(req,off)
    # Even a buyer's match override cannot invent an amount per priced pack.
    match.user_override_approved=True
    result=optimise_procurement("test",[req],{"r":[off]},{off.id:match},ProjectConstraints())
    assert not result.plans


def test_gauge_and_missing_stranded_spec_are_hard_gates():
    req=RequirementSpec(id="r",item_name="22 AWG Wire",quantity=500,unit="meters",hard_specs={"wire_gauge_awg":22,"conductor_type":"stranded"})
    unknown=offer("22 AWG Wire 50 Meter",54800)
    mismatch=offer("18 AWG Stranded Wire 50 Meter",54800)
    assert evaluate_product_match(req,unknown).match_status == MatchStatus.INSUFFICIENT_EVIDENCE
    assert evaluate_product_match(req,mismatch).match_status == MatchStatus.INCOMPATIBLE


def test_budget_exception_is_not_recommended():
    req=RequirementSpec(id="r",item_name="Solder wire",quantity=500,unit="grams")
    off=offer("Solder wire 500g",900000)
    result=optimise_procurement("test",[req],{"r":[off]},{off.id:evaluate_product_match(req,off)},ProjectConstraints(budget_paise=800000))
    assert result.plans[0].decision_readiness == "over_budget"
    assert not any(p.is_recommended for p in result.plans)


def test_unverified_shipping_profile_is_unknown_not_a_free_shipping_claim():
    req=RequirementSpec(id="r",item_name="Solder wire",quantity=500,unit="grams")
    off=offer("Solder wire 500g",347300).model_copy(update={"base_shipping_paise":4000,"free_shipping_threshold_paise":99900})
    result=optimise_procurement("test",[req],{"r":[off]},{off.id:evaluate_product_match(req,off)},ProjectConstraints())
    plan=result.plans[0]
    assert plan.total_known_cost_paise == 347300
    assert plan.supplier_summaries[0].shipping_unknown
    assert plan.supplier_summaries[0].shipping_paise is None

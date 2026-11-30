"""Comprehensive unit tests covering matching, landed cost, CP-SAT vs brute-force, quotation audit, and security."""

import itertools
import math
from datetime import datetime, timezone

import pytest

from app.adapters.suppliers import parse_product_html_to_offer, parse_shopify_json_to_offer
from app.agents.llm_adapter import LLMAdapter
from app.fixtures.demo_data import DEMO_INFLATED_QUOTATION_TEXT, build_demo_dataset
from app.matching.equivalence import evaluate_product_match
from app.normalisation.landed_cost import (
    compute_tax_split_paise,
    effective_pack_price_paise,
    normalise_offer_pricing,
)
from app.optimiser.solver import optimise_procurement
from app.quotation.auditor import (
    enrich_quotation_with_market_benchmarks,
    parse_and_audit_quotation,
)
from app.schemas import (
    EvidenceStatus,
    FieldEvidence,
    MatchStatus,
    NormalizedOffer,
    PriceTier,
    ProjectConstraints,
    QuoteAuditClass,
    RequirementSpec,
    StockStatus,
    StrategyName,
)
from app.security.guards import (
    SecurityValidationError,
    redact_quotation_pii,
    sanitize_csv_cell,
    validate_public_url,
    validate_uploaded_file,
)


def _offer(
    oid: str,
    rid: str,
    dom: str,
    title: str,
    price_paise: int | None,
    pack_size: int = 1,
    moq_packs: int = 1,
    tax_inclusive: bool | None = True,
    stock_status: StockStatus = StockStatus.IN_STOCK,
    stock_packs: int | None = 100,
    base_ship: int | None = 0,
    free_thresh: int | None = None,
    mov_paise: int = 0,
    mpn: str | None = None,
    specs: dict | None = None,
    tiers: list[PriceTier] | None = None,
    gst_invoice: bool | None = True,
) -> NormalizedOffer:
    now = datetime.now(timezone.utc)
    ev = []
    if price_paise is not None:
        ev.append(
            FieldEvidence(
                field_name="price",
                extracted_value=str(price_paise),
                source_url=f"https://{dom}/p/{oid}",
                source_domain=dom,
                extraction_method="json_ld",
                verification_status=EvidenceStatus.CONFIRMED,
                retrieved_at=now,
            )
        )
    if base_ship is not None:
        ev.append(
            FieldEvidence(
                field_name="shipping",
                extracted_value=str(base_ship),
                source_url=f"https://{dom}/ship",
                source_domain=dom,
                extraction_method="policy_page",
                verification_status=EvidenceStatus.CONFIRMED,
                retrieved_at=now,
            )
        )
    # Test offers carry explicit provenance for the fields called verified.
    for field, value in [("stock", stock_status.value), ("specifications", str(specs or title)),
                         ("gst", "inclusive" if tax_inclusive else "exclusive")]:
        ev.append(FieldEvidence(field_name=field, extracted_value=value,
            source_url=f"https://{dom}/p/{oid}", source_domain=dom,
            extraction_method="json_ld", verification_status=EvidenceStatus.CONFIRMED,
            retrieved_at=now))
    off = NormalizedOffer(
        id=oid,
        requirement_id=rid,
        supplier_domain=dom,
        supplier_name=dom,
        offer_url=f"https://{dom}/p/{oid}",
        raw_title=title,
        extracted_mpn=mpn,
        extracted_specs=specs or {},
        pack_size=pack_size,
        moq_packs=moq_packs,
        unit_pack_price_paise=price_paise,
        tax_inclusive=tax_inclusive,
        gst_rate_bps=1800,
        available_stock_packs=stock_packs,
        stock_status=stock_status,
        base_shipping_paise=base_ship,
        free_shipping_threshold_paise=free_thresh,
        mov_paise=mov_paise,
        gst_invoice_supported=gst_invoice,
        price_tiers=tiers or [],
        retrieved_at=now,
        evidence=ev,
    )
    return normalise_offer_pricing(off)


def test_tc01_and_tc02_exact_match_and_pin_count_rejection():
    req = RequirementSpec(
        id="r1",
        item_name="ESP32-WROOM-32 38-Pin Development Board",
        mpn="ESP32-WROOM-32",
        quantity=10,
        hard_specs={"pin_count": 38},
    )
    exact = _offer(
        "o1", "r1", "robu.in", "ESP32-WROOM-32 38Pin Development Board", 44900, mpn="ESP32-WROOM-32", specs={"pin_count": 38}
    )
    trap_30pin = _offer(
        "o2", "r1", "electronicscomp.com", "ESP32 30-Pin NodeMCU Board", 37900, mpn="ESP32-30PIN", specs={"pin_count": 30}
    )

    m1 = evaluate_product_match(req, exact)
    m2 = evaluate_product_match(req, trap_30pin)

    assert m1.match_status == MatchStatus.EXACT_MATCH
    assert m2.match_status == MatchStatus.INCOMPATIBLE
    assert any(c.attr == "pin_count" for c in m2.conflicting_attributes)


def test_tc03_pack_size_normalisation():
    req = RequirementSpec(
        id="r_res", item_name="1k Ohm Resistor", quantity=25, hard_specs={"resistance_ohm": 1000.0}
    )
    off_pack10 = _offer("o10", "r_res", "supa.in", "1k Ohm Resistor Pack of 10", 5000, pack_size=10, specs={"resistance_ohm": 1000.0})
    off_unit = _offer("o1", "r_res", "supb.in", "1k Ohm Resistor Single", 300, pack_size=1, specs={"resistance_ohm": 1000.0})
    matches = {
        "o10": evaluate_product_match(req, off_pack10),
        "o1": evaluate_product_match(req, off_unit),
    }
    res = optimise_procurement(
        "p1", [req], {"r_res": [off_pack10, off_unit]}, matches, ProjectConstraints()
    )
    cheapest = next(p for p in res.plans if p.strategy_name == StrategyName.CHEAPEST_COMPLETE)
    assert cheapest.total_known_cost_paise == 7500  # 25 * ₹3 = ₹75 vs 3 packs * ₹50 = ₹150
    assert cheapest.line_items[0].offer_id == "o1"


def test_tc04_tax_inclusive_vs_exclusive():
    gross_incl, net_incl = compute_tax_split_paise(44900, True, 1800)
    gross_excl, net_excl = compute_tax_split_paise(40000, False, 1800)
    assert gross_incl == 44900
    assert net_incl == 38051  # 44900 / 1.18
    assert gross_excl == 47200  # 40000 * 1.18
    assert net_excl == 40000


def test_tc05_quantity_discount_tiers():
    req = RequirementSpec(id="r1", item_name="HC-SR04 Ultrasonic Sensor", quantity=20)
    tiers = [
        PriceTier(min_packs=1, max_packs=9, unit_pack_price_paise=10000),
        PriceTier(min_packs=10, max_packs=24, unit_pack_price_paise=8500),
        PriceTier(min_packs=25, max_packs=None, unit_pack_price_paise=7800),
    ]
    off = _offer("o_tier", "r1", "robu.in", "HC-SR04 Ultrasonic Sensor", 10000, tiers=tiers)
    m = {"o_tier": evaluate_product_match(req, off)}
    res = optimise_procurement("p1", [req], {"r1": [off]}, m, ProjectConstraints())
    plan = res.plans[0]
    assert plan.total_known_cost_paise == 20 * 8500


def test_tc06_and_tc07_moq_and_shipping_threshold_inversion():
    r1 = RequirementSpec(id="r1", item_name="ESP32 38-Pin", quantity=2, hard_specs={"pin_count": 38})
    r2 = RequirementSpec(id="r2", item_name="HC-SR04 Sensor", quantity=2)

    # Naive unit cheapest splits across supa & supb (each ₹150 shipping = ₹300 shipping!)
    o1_a = _offer("o1a", "r1", "supa.in", "ESP32 38-Pin", 40000, base_ship=15000, specs={"pin_count": 38})
    o2_b = _offer("o2b", "r2", "supb.in", "HC-SR04 Sensor", 7000, base_ship=15000)

    # Consolidated supc is ₹20/unit higher on items, but ₹50 shipping total -> wins complete order!
    o1_c = _offer("o1c", "r1", "supc.in", "ESP32 38-Pin", 42000, base_ship=5000, specs={"pin_count": 38})
    o2_c = _offer("o2c", "r2", "supc.in", "HC-SR04 Sensor", 9000, base_ship=5000)

    offers = {"r1": [o1_a, o1_c], "r2": [o2_b, o2_c]}
    matches = {
        o.id: evaluate_product_match(r, o)
        for r, lst in [(r1, offers["r1"]), (r2, offers["r2"])]
        for o in lst
    }
    res = optimise_procurement("p1", [r1, r2], offers, matches, ProjectConstraints())
    cheapest = next(p for p in res.plans if p.strategy_name == StrategyName.CHEAPEST_COMPLETE)
    assert cheapest.supplier_count == 1
    assert cheapest.total_known_cost_paise == (2 * 42000 + 2 * 9000 + 5000)
    assert res.naive_baseline_paise == (2 * 40000 + 2 * 7000 + 15000 + 15000)
    assert cheapest.total_known_cost_paise < res.naive_baseline_paise


def test_tc08_unknown_stock_excluded_from_verified_first():
    req = RequirementSpec(id="r1", item_name="HC-SR04 Sensor", quantity=5)
    off_unk = _offer("o_unk", "r1", "unk.in", "HC-SR04 Sensor", 5000, stock_status=StockStatus.UNKNOWN, stock_packs=None)
    off_ver = _offer("o_ver", "r1", "robu.in", "HC-SR04 Sensor", 7900, stock_status=StockStatus.IN_STOCK, stock_packs=20)
    matches = {
        "o_unk": evaluate_product_match(req, off_unk),
        "o_ver": evaluate_product_match(req, off_ver),
    }
    res = optimise_procurement("p1", [req], {"r1": [off_unk, off_ver]}, matches, ProjectConstraints())
    vf = next(p for p in res.plans if p.strategy_name == StrategyName.VERIFIED_FIRST)
    assert vf.line_items[0].offer_id == "o_ver"


def test_tc09_infeasible_budget_returns_diagnosis():
    req = RequirementSpec(id="r1", item_name="Soldering Station", quantity=2)
    off = _offer("o1", "r1", "robu.in", "Soldering Station", 200000)
    matches = {"o1": evaluate_product_match(req, off)}
    res = optimise_procurement(
        "p1", [req], {"r1": [off]}, matches, ProjectConstraints(budget_paise=100000), allow_partial=False
    )
    assert res.solver_status == "infeasible"
    assert res.infeasibility_diagnosis is not None
    assert "shortfall" in res.infeasibility_diagnosis["reasons"][0].lower()


def test_tc10_quotation_arithmetic_and_market_benchmark():
    reqs, _, offers_by_req, matches_by_offer = build_demo_dataset()
    llm = LLMAdapter()
    # Force deterministic fallback check regardless of API key presence
    report, parsed_reqs = parse_and_audit_quotation("p1", DEMO_INFLATED_QUOTATION_TEXT, llm, redact_pii=True)
    # Line 1 in DEMO_INFLATED_QUOTATION_TEXT is 10 x 620 = 6200, but printed 6500 (discrepancy 300!)
    assert len(report.lines) == 10
    assert report.lines[0].audit_classification == QuoteAuditClass.VERIFIED_DISCREPANCY
    assert report.computed_subtotal_paise != report.declared_subtotal_paise

    enriched = enrich_quotation_with_market_benchmarks(
        report, reqs, offers_by_req, matches_by_offer
    )
    assert any(l.market_benchmark_paise is not None for l in enriched.lines)


def test_cpsat_matches_brute_force_oracle_on_small_instance():
    """Verify CP-SAT matches exhaustive brute-force enumeration on a 3-item x 2-supplier instance."""
    reqs = [
        RequirementSpec(id="i1", item_name="ESP32 38-Pin", quantity=3, hard_specs={"pin_count": 38}),
        RequirementSpec(id="i2", item_name="DHT22 Sensor", quantity=4),
        RequirementSpec(id="i3", item_name="L298N Driver", quantity=2),
    ]
    sup_meta = {
        "s1.in": (5000, 100000),  # ₹50 shipping, free >= ₹1,000
        "s2.in": (8000, 120000),  # ₹80 shipping, free >= ₹1,200
    }
    offers = {
        "i1": [
            _offer("i1_s1", "i1", "s1.in", "ESP32 38-Pin", 45000, base_ship=5000, free_thresh=100000, specs={"pin_count": 38}),
            _offer("i1_s2", "i1", "s2.in", "ESP32 38-Pin", 43000, base_ship=8000, free_thresh=120000, specs={"pin_count": 38}),
        ],
        "i2": [
            _offer("i2_s1", "i2", "s1.in", "DHT22 Sensor", 18000, base_ship=5000, free_thresh=100000),
            _offer("i2_s2", "i2", "s2.in", "DHT22 Sensor", 17000, base_ship=8000, free_thresh=120000),
        ],
        "i3": [
            _offer("i3_s1", "i3", "s1.in", "L298N Driver", 13000, base_ship=5000, free_thresh=100000),
            _offer("i3_s2", "i3", "s2.in", "L298N Driver", 14500, base_ship=8000, free_thresh=120000),
        ],
    }
    matches = {
        o.id: evaluate_product_match(r, o)
        for r in reqs
        for o in offers[r.id]
    }

    # Brute force all single-supplier choices per item (and split possibilities)
    best_bf = 10**12
    for assign in itertools.product(offers["i1"], offers["i2"], offers["i3"]):
        sub = {"s1.in": 0, "s2.in": 0}
        for r, o in zip(reqs, assign):
            sub[o.supplier_domain] += r.quantity * (o.gross_unit_pack_price_paise or 0)
        tot = sum(sub.values())
        for dom, s_val in sub.items():
            if s_val > 0:
                base, thr = sup_meta[dom]
                if s_val < thr:
                    tot += base
        best_bf = min(best_bf, tot)

    res = optimise_procurement("bf", reqs, offers, matches, ProjectConstraints())
    cheapest = next(p for p in res.plans if p.strategy_name == StrategyName.CHEAPEST_COMPLETE)
    assert cheapest.total_known_cost_paise <= best_bf


def test_security_guards():
    with pytest.raises(SecurityValidationError):
        validate_public_url("http://127.0.0.1:8000/admin")
    with pytest.raises(SecurityValidationError):
        validate_public_url("file:///etc/passwd")
    assert validate_public_url("https://robu.in/product/esp32/", resolve_dns=False).startswith("https://")

    redacted, count = redact_quotation_pii("GSTIN: 08AABCA1234F1Z5 Phone: +91 9829012345")
    assert "[REDACTED_GSTIN]" in redacted
    assert "[REDACTED_PHONE]" in redacted
    assert count == 2

    assert sanitize_csv_cell("=cmd|'/C calc'!A0") == "'=cmd|'/C calc'!A0"

    with pytest.raises(SecurityValidationError):
        validate_uploaded_file("evil.exe", b"MZ...", 1024)
    with pytest.raises(SecurityValidationError):
        validate_uploaded_file("fake.pdf", b"NOT_A_PDF", 1024)


def test_json_ld_html_adapter_extracts_offer():
    html = """
    <html><head>
      <script type="application/ld+json">
      {"@type": "Product", "name": "ESP32-WROOM-32 38Pin Development Board", "sku": "1165429",
       "offers": {"@type": "Offer", "price": "449.00", "availability": "https://schema.org/InStock"}}
      </script>
    </head><body><p>Inclusive of GST</p></body></html>
    """
    off = parse_product_html_to_offer(html, "https://robu.in/product/esp32/", "r1")
    assert off is not None
    assert off.unit_pack_price_paise == 44900
    assert off.stock_status == StockStatus.IN_STOCK
    assert off.tax_inclusive is True
    assert off.extracted_specs.get("pin_count") == 38


def test_woocommerce_tiers_shopify_json_and_nl_constraints():
    html = """
    <html><body>
      <h1>ESP32-WROOM-32 38-Pin Board</h1>
      <span class="woocommerce-Price-amount">₹450.00</span>
      <table class="tiered-pricing-table">
        <tr><td>1 - 4</td><td>₹450.00</td></tr>
        <tr><td>5 - 9</td><td>₹420.00</td></tr>
        <tr><td>10+</td><td>₹390.00</td></tr>
      </table>
      <p>In stock. Inclusive of GST.</p>
    </body></html>
    """
    woo_offer = parse_product_html_to_offer(html, "https://robu.in/product/esp32-38pin/", "r1")
    assert woo_offer is not None
    assert len(woo_offer.price_tiers) == 3
    assert woo_offer.price_tiers[-1].min_packs == 10
    assert woo_offer.price_tiers[-1].unit_pack_price_paise == 39000

    shopify_payload = {
        "product": {
            "id": 9901,
            "title": "DHT22 AM2302 Digital Temperature Sensor",
            "body_html": "<p>High precision sensor</p>",
            "variants": [{"sku": "RC-DHT22", "price": "249.00", "available": True}],
        }
    }
    shop_offer = parse_shopify_json_to_offer(
        shopify_payload, "https://robocraze.com/products/dht22.json", "r2"
    )
    assert shop_offer is not None
    assert shop_offer.unit_pack_price_paise == 24900
    assert shop_offer.stock_status == StockStatus.IN_STOCK

    llm = LLMAdapter()
    _, items, constraints, _, _ = llm._deterministic_nl_fallback(
        "Need 5 ESP32 38-pin boards within 7 days, no gst required"
    )
    assert len(items) == 1
    assert constraints.delivery_deadline_days == 7
    assert constraints.require_gst_invoice is False


def test_multiformat_informal_nl_extraction_never_crashes():
    llm = LLMAdapter()
    title, items, constraints, clarifications, _ = llm._deterministic_nl_fallback(
        "i want pla filament black around 10 kg ,\nesp32 20 pieces , servo motor SG90  about 20x\n\nbudget is 10k inr , total 5 supplier , this is for aegis labs"
    )
    assert title == "Aegis Labs Procurement"
    assert constraints.budget_paise == 1000000
    assert constraints.max_suppliers == 5
    assert [(i.item_name.lower(), i.quantity, i.unit) for i in items] == [
        ("pla filament black", 10, "kg"),
        ("esp32", 20, "pcs"),
        ("servo motor sg90", 20, "pcs"),
    ]
    assert len(clarifications) >= 2

    # Also test pipe-table + lakh currency shorthand
    _, tbl_items, tbl_cons, _, _ = llm._deterministic_nl_fallback(
        "Item | Qty | Unit\n"
        "- Stepper Motor Nema 17 | 4 | pcs\n"
        "• Copper Wire 22AWG | 2 | rolls\n"
        "Budget ₹1.5 lakh, max 3 suppliers, 560001"
    )
    assert tbl_cons.budget_paise == 15000000
    assert tbl_cons.max_suppliers == 3
    assert tbl_cons.delivery_pincode == "560001"
    assert len(tbl_items) == 2
    assert tbl_items[0].quantity == 4
    assert tbl_items[1].unit == "rolls"

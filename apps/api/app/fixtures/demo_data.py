"""Explicitly labelled offline demonstration dataset for resilient fallback & deterministic tests.

All offers in this module carry `is_demo_cached=True` and `extraction_method="demo_snapshot"`
so the UI and API never misrepresent cached demonstration fixtures as live Scrapingdog results.
"""

from datetime import datetime, timezone
from typing import Dict, List, Tuple

from app.adapters.suppliers import KNOWN_SUPPLIERS
from app.matching.equivalence import evaluate_product_match
from app.normalisation.landed_cost import normalise_offer_pricing
from app.schemas import (
    EvidenceStatus,
    FieldEvidence,
    NormalizedOffer,
    ProductMatchResult,
    ProjectConstraints,
    RequirementSpec,
    StockStatus,
)


DEMO_PROJECT_TITLE = "University IoT & Robotics Lab Restock (Demo Benchmark)"

DEMO_NATURAL_LANGUAGE_PROMPT = (
    "I need to purchase electronics equipment for a university IoT & robotics laboratory "
    "(delivery pincode 302022). Maximum budget is ₹35,000, GST tax invoice is mandatory, "
    "and preferably consolidate to no more than 3 suppliers. Items needed: "
    "10 ESP32-WROOM-32 38-pin boards, 20 HC-SR04 ultrasonic sensors, 10 DHT22 sensors, "
    "10 L298N motor drivers, 5 auto-ranging digital multimeters, 4 60W temperature-controlled "
    "soldering stations, 20 830-point breadboards, 30 jumper wire sets (40-pin), "
    "5 12V 2A DC power adapters, and 100 1k ohm 1/4W resistors."
)

DEMO_INFLATED_QUOTATION_TEXT = """
SUPPLIER: Apex Campus Tech Supplies Pvt Ltd
QUOTE NO: Q-2026-1189 | DATE: 2026-11-24 | VALID UNTIL: 2026-12-10
GSTIN: 08AABCA1234F1Z5 | PHONE: +91 9829012345 | EMAIL: sales@apexcampustech.example

LINE ITEMS (Prices Excl. 18% GST):
1 | ESP32 Development Board | 10 | 620.00 | 6500.00
2 | HC-SR04 Ultrasonic Sensor | 20 | 115.00 | 2300.00
3 | DHT22 Temperature & Humidity Sensor | 10 | 260.00 | 2600.00
4 | L298N Dual H-Bridge Motor Driver | 10 | 185.00 | 1850.00
5 | Digital Multimeter Auto-Ranging | 5 | 950.00 | 4750.00
6 | Soldering Station 60W Temp Controlled | 4 | 2650.00 | 10600.00
7 | 830-Point Breadboard | 20 | 110.00 | 2200.00
8 | Jumper Wire Set 40-pin | 30 | 90.00 | 2700.00
9 | 12V 2A DC Adapter | 5 | 240.00 | 1200.00
10 | 1k Ohm 1/4W Resistor | 100 | 2.50 | 250.00

SUBTOTAL: 34950.00
GST @ 18%: 6291.00
SHIPPING & HANDLING: 450.00
GRAND TOTAL: 41691.00
PAYMENT TERMS: 100% Advance via NEFT | WARRANTY: 6 months seller warranty | DELIVERY: 7-10 days
"""


def _ev(
    field: str, val: str, snippet: str, url: str, dom: str, status: EvidenceStatus = EvidenceStatus.CONFIRMED
) -> FieldEvidence:
    return FieldEvidence(
        field_name=field,  # type: ignore[arg-type]
        extracted_value=val,
        supporting_snippet=snippet,
        source_url=url,
        source_domain=dom,
        extraction_method="demo_snapshot",
        verification_status=status,
        retrieved_at=datetime.now(timezone.utc),
    )


def _make_offer(
    offer_id: str,
    req_id: str,
    dom: str,
    url: str,
    sku: str,
    title: str,
    price_paise: int,
    pack_size: int = 1,
    tax_inclusive: bool = True,
    stock_status: StockStatus = StockStatus.IN_STOCK,
    stock_packs: int | None = 50,
    delivery_days: int = 4,
    specs: dict | None = None,
    mpn: str | None = None,
) -> NormalizedOffer:
    prof = KNOWN_SUPPLIERS[dom]
    ship_val = f"₹{(prof.base_shipping_paise or 0)/100:.0f} (free >= ₹{(prof.free_shipping_threshold_paise or 0)/100:.0f})"
    off = NormalizedOffer(
        id=offer_id,
        requirement_id=req_id,
        supplier_domain=dom,
        supplier_name=prof.display_name,
        supplier_type=prof.supplier_type,
        offer_url=url,
        supplier_sku=sku,
        raw_title=title,
        extracted_mpn=mpn,
        extracted_specs=specs or {},
        pack_size=pack_size,
        moq_packs=1,
        unit_pack_price_paise=price_paise,
        tax_inclusive=tax_inclusive,
        gst_rate_bps=1800,
        available_stock_packs=stock_packs,
        stock_status=stock_status,
        estimated_delivery_days=delivery_days,
        base_shipping_paise=prof.base_shipping_paise,
        free_shipping_threshold_paise=prof.free_shipping_threshold_paise,
        mov_paise=prof.mov_paise,
        gst_invoice_supported=prof.gst_invoice_supported,
        is_demo_cached=True,
        retrieved_at=datetime.now(timezone.utc),
        evidence=[
            _ev("price", f"₹{price_paise/100:.2f}", f"Demo snapshot listing: {title}", url, dom),
            _ev("stock", stock_status.value, f"Demo snapshot availability: {stock_status.value}", url, dom),
            _ev("specifications", str(specs or title), title, url, dom),
            _ev("shipping", ship_val, f"{prof.display_name} standard shipping policy", prof.shipping_policy_url or url, dom, EvidenceStatus.ESTIMATED),
            _ev("gst", "inclusive" if tax_inclusive else "exclusive (+18%)", "GST invoice eligible", url, dom),
        ],
    )
    return normalise_offer_pricing(off)


def build_demo_dataset() -> Tuple[
    List[RequirementSpec],
    ProjectConstraints,
    Dict[str, List[NormalizedOffer]],
    Dict[str, ProductMatchResult],
]:
    """Build the 10-SKU university lab benchmark with realistic variant traps and shipping trade-offs."""
    reqs = [
        RequirementSpec(
            id="req-esp32",
            item_name="ESP32-WROOM-32 38-Pin Development Board",
            mpn="ESP32-WROOM-32",
            quantity=10,
            hard_specs={"pin_count": 38},
            soft_prefs={"usb_bridge": "CP2102"},
        ),
        RequirementSpec(
            id="req-hcsr04",
            item_name="HC-SR04 Ultrasonic Distance Sensor",
            mpn="HC-SR04",
            quantity=20,
            hard_specs={"voltage_v": 5.0},
        ),
        RequirementSpec(
            id="req-dht22",
            item_name="DHT22 (AM2302) Digital Temp & Humidity Sensor",
            mpn="DHT22",
            quantity=10,
        ),
        RequirementSpec(
            id="req-l298n",
            item_name="L298N Dual H-Bridge Motor Driver Module",
            mpn="L298N",
            quantity=10,
        ),
        RequirementSpec(
            id="req-dmm",
            item_name="Auto-Ranging Digital Multimeter",
            quantity=5,
        ),
        RequirementSpec(
            id="req-solder",
            item_name="60W Temperature-Controlled Soldering Station",
            quantity=4,
            hard_specs={"power_w": 60.0},
        ),
        RequirementSpec(
            id="req-breadboard",
            item_name="830-Point Solderless Breadboard",
            quantity=20,
        ),
        RequirementSpec(
            id="req-jumper",
            item_name="Jumper Wire Set (40-pin pack)",
            quantity=30,
        ),
        RequirementSpec(
            id="req-adapter",
            item_name="12V 2A DC Regulated Power Adapter",
            quantity=5,
            hard_specs={"voltage_v": 12.0, "current_a": 2.0},
        ),
        RequirementSpec(
            id="req-resistor",
            item_name="1k Ohm 1/4W Carbon Film Resistor",
            quantity=100,
            hard_specs={"resistance_ohm": 1000.0},
        ),
    ]

    constraints = ProjectConstraints(
        budget_paise=3500000,  # ₹35,000
        max_suppliers=3,
        delivery_pincode="302022",
        require_gst_invoice=True,
        claim_itc=False,
    )

    offers_by_req: Dict[str, List[NormalizedOffer]] = {
        "req-esp32": [
            # Exact match on Robu.in (SKU 1165429, ₹449 incl. GST)
            _make_offer("off-esp-robu", "req-esp32", "robu.in", "https://robu.in/product/esp32-38pin-development-board-wifibluetooth-ultra-low-power-consumption-dual-core/", "1165429", "ESP32-WROOM-32 38Pin Development Board CP2102 (WiFi + Bluetooth)", 44900, mpn="ESP32-WROOM-32", specs={"pin_count": 38, "usb_bridge": "CP2102"}),
            # Cheaper 30-pin TRAP on ElectronicsComp (must be rejected!)
            _make_offer("off-esp-ecomp-30p", "req-esp32", "electronicscomp.com", "https://www.electronicscomp.com/esp32-30pin-development-board", "EC-ESP30", "ESP32 30-Pin NodeMCU Development Board WiFi + Bluetooth", 37900, mpn="ESP32-30PIN", specs={"pin_count": 30}),
            # Valid 38-pin on Robocraze
            _make_offer("off-esp-craze", "req-esp32", "robocraze.com", "https://robocraze.com/products/esp32-38-pin-development-board", "RC-ESP38", "ESP32 38-Pin WiFi + Bluetooth NodeMCU Development Board CP2102", 43500, mpn="ESP32-WROOM-32", specs={"pin_count": 38, "usb_bridge": "CP2102"}),
            # DigiKey India excl GST + ₹1,200 shipping trap
            _make_offer("off-esp-dk", "req-esp32", "digikey.in", "https://www.digikey.in/en/products/detail/espressif-systems/ESP32-DEVKITC-32E", "1965-ESP32-ND", "Espressif ESP32-WROOM-32E 38-Pin DevKitC", 78000, tax_inclusive=False, mpn="ESP32-WROOM-32", specs={"pin_count": 38}),
        ],
        "req-hcsr04": [
            _make_offer("off-hc-robu", "req-hcsr04", "robu.in", "https://robu.in/product/hc-sr04-ultrasonic-range-finder/", "1021", "HC-SR04 Ultrasonic Distance Sensor Module 5V", 7900, mpn="HC-SR04", specs={"voltage_v": 5.0}),
            _make_offer("off-hc-ecomp", "req-hcsr04", "electronicscomp.com", "https://www.electronicscomp.com/hc-sr04-ultrasonic-sensor", "EC-HC04", "HC-SR04 Ultrasonic Sensor 5V", 6500, mpn="HC-SR04", specs={"voltage_v": 5.0}),
            _make_offer("off-hc-craze", "req-hcsr04", "robocraze.com", "https://robocraze.com/products/hc-sr04-ultrasonic-sensor", "RC-HC04", "HC-SR04 Ultrasonic Distance Sensor 5V", 7500, mpn="HC-SR04", specs={"voltage_v": 5.0}),
        ],
        "req-dht22": [
            # Cheaper DHT11 TRAP (must be rejected!)
            _make_offer("off-dht11-trap", "req-dht22", "electronicscomp.com", "https://www.electronicscomp.com/dht11-sensor-module", "EC-DHT11", "DHT11 Digital Temperature and Humidity Sensor Module", 7500, mpn="DHT11"),
            _make_offer("off-dht22-robu", "req-dht22", "robu.in", "https://robu.in/product/dht22-am2302-digital-temperature-humidity-sensor/", "2310", "DHT22 AM2302 Digital Temperature and Humidity Sensor Module", 18500, mpn="DHT22"),
            _make_offer("off-dht22-craze", "req-dht22", "robocraze.com", "https://robocraze.com/products/dht22-temperature-humidity-sensor", "RC-DHT22", "DHT22 Digital Temperature and Humidity Sensor", 19500, mpn="DHT22"),
        ],
        "req-l298n": [
            _make_offer("off-l298-robu", "req-l298n", "robu.in", "https://robu.in/product/l298n-based-motor-driver-module-2a/", "1045", "L298N Dual H-Bridge Motor Driver Module 2A", 13900, mpn="L298N"),
            _make_offer("off-l298-ecomp", "req-l298n", "electronicscomp.com", "https://www.electronicscomp.com/l298n-motor-driver", "EC-L298", "L298N Dual H-Bridge Motor Driver Module", 12500, mpn="L298N"),
            _make_offer("off-l298-rk", "req-l298n", "robokits.co.in", "https://robokits.co.in/motor-drivers/l298n-motor-driver", "RKI-L298", "L298N Dual H-Bridge Motor Driver", 14500, mpn="L298N"),
        ],
        "req-dmm": [
            _make_offer("off-dmm-robu", "req-dmm", "robu.in", "https://robu.in/product/pro-range-digital-multimeter/", "3301", "Pro-Range Auto-Ranging Digital Multimeter (AC/DC)", 74900),
            _make_offer("off-dmm-amz", "req-dmm", "amazon.in", "https://www.amazon.in/dp/B08DEMO01", "B08DEMO01", "UNI-T UT33A+ Auto-Ranging Digital Multimeter", 82000, delivery_days=2),
            _make_offer("off-dmm-e14", "req-dmm", "in.element14.com", "https://in.element14.com/tenma/multimeter", "E14-DMM", "Tenma Auto-Ranging Digital Multimeter", 115000, tax_inclusive=False),
        ],
        "req-solder": [
            _make_offer("off-sol-robu", "req-solder", "robu.in", "https://robu.in/product/60w-temperature-controlled-soldering-station/", "4102", "60W Temperature-Controlled Soldering Station", 219900, specs={"power_w": 60.0}),
            _make_offer("off-sol-amz", "req-solder", "amazon.in", "https://www.amazon.in/dp/B08DEMO02", "B08DEMO02", "Soldron 60W Temperature-Controlled Soldering Station", 235000, delivery_days=2, specs={"power_w": 60.0}),
            # 25W cheaper soldering iron TRAP (hard mismatch < 60W!)
            _make_offer("off-sol-25w-trap", "req-solder", "electronicscomp.com", "https://www.electronicscomp.com/25w-soldering-iron", "EC-S25", "25W Basic Soldering Iron", 29900, specs={"power_w": 25.0}),
        ],
        "req-breadboard": [
            _make_offer("off-bb-robu", "req-breadboard", "robu.in", "https://robu.in/product/mb-102-830-point-solderless-breadboard/", "1105", "MB-102 830-Point Solderless Breadboard", 7900),
            _make_offer("off-bb-ecomp", "req-breadboard", "electronicscomp.com", "https://www.electronicscomp.com/830-point-breadboard", "EC-BB830", "830-Point Solderless Breadboard", 6900),
            _make_offer("off-bb-craze", "req-breadboard", "robocraze.com", "https://robocraze.com/products/830-points-solderless-breadboard", "RC-BB830", "830-Point Solderless Breadboard", 7500),
        ],
        "req-jumper": [
            _make_offer("off-jmp-robu", "req-jumper", "robu.in", "https://robu.in/product/40-pin-dupont-jumper-wire-set/", "1208", "Jumper Wire Set 40-pin (M-M / M-F)", 5900),
            _make_offer("off-jmp-ecomp", "req-jumper", "electronicscomp.com", "https://www.electronicscomp.com/jumper-wire-40-pin", "EC-JMP40", "Jumper Wire Set 40-pin Pack", 4900),
            _make_offer("off-jmp-craze", "req-jumper", "robocraze.com", "https://robocraze.com/products/jumper-wire-set-40-pin", "RC-JMP40", "Jumper Wire Set 40-pin", 5500),
        ],
        "req-adapter": [
            # 12V 1A TRAP (hard mismatch < 2A!)
            _make_offer("off-adp-1a-trap", "req-adapter", "electronicscomp.com", "https://www.electronicscomp.com/12v-1a-adapter", "EC-12V1A", "12V 1A DC Power Adapter", 11000, specs={"voltage_v": 12.0, "current_a": 1.0}),
            _make_offer("off-adp-robu", "req-adapter", "robu.in", "https://robu.in/product/12v-2a-dc-power-adapter/", "1502", "12V 2A DC Regulated Power Adapter", 16900, specs={"voltage_v": 12.0, "current_a": 2.0}),
            _make_offer("off-adp-craze", "req-adapter", "robocraze.com", "https://robocraze.com/products/12v-2a-power-adapter", "RC-12V2A", "12V 2A DC Regulated Power Adapter", 17500, specs={"voltage_v": 12.0, "current_a": 2.0}),
        ],
        "req-resistor": [
            # Pack of 10 vs Pack of 100 comparison
            _make_offer("off-res-robu-100", "req-resistor", "robu.in", "https://robu.in/product/1k-ohm-0-25w-resistor-pack-of-100/", "1801", "1k Ohm 1/4W Carbon Film Resistor (Pack of 100)", 4500, pack_size=100, specs={"resistance_ohm": 1000.0}),
            _make_offer("off-res-ecomp-10", "req-resistor", "electronicscomp.com", "https://www.electronicscomp.com/1k-ohm-resistor-pack-10", "EC-R1K", "1k Ohm 1/4W Resistor (Pack of 10)", 800, pack_size=10, specs={"resistance_ohm": 1000.0}),
            _make_offer("off-res-rk-100", "req-resistor", "robokits.co.in", "https://robokits.co.in/resistors/1k-ohm-100-pack", "RK-R1K", "1k Ohm 1/4W Carbon Film Resistor (Pack of 100)", 5000, pack_size=100, specs={"resistance_ohm": 1000.0}),
        ],
    }

    matches_by_offer: Dict[str, ProductMatchResult] = {}
    for req in reqs:
        for off in offers_by_req[req.id or ""]:
            matches_by_offer[off.id] = evaluate_product_match(req, off)

    return reqs, constraints, offers_by_req, matches_by_offer

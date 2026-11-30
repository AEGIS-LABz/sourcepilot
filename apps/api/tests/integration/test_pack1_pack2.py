"""Integration tests for Pack 1 & Pack 2 Scrapingdog showcase upgrades."""

import json
import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters.suppliers import (
    corroborate_supplier_policy_html,
    parse_amazon_offers_to_offers,
    parse_product_html_to_offer,
    shopify_json_url,
)
from app.main import app
from app.research.coordinator import ResearchOrchestrator
from app.schemas import EvidenceStatus, ProjectConstraints, RequirementSpec
from app.scrapingdog.client import ScrapingdogClient


def test_shopify_url_amazon_offers_and_policy_corroboration():
    assert shopify_json_url("https://robocraze.com/products/esp32-devkit") == "https://robocraze.com/products/esp32-devkit.json"
    assert shopify_json_url("https://robu.in/product/esp32/") is None

    offers = parse_amazon_offers_to_offers(
        {"offers": [{"seller": "Appario B2B", "price": "₹449.00", "availability": "In stock"}]},
        "B09TEST123",
        "r1",
        "ESP32 38-pin Board",
    )
    assert len(offers) == 1
    assert offers[0].unit_pack_price_paise == 44900
    assert "Appario B2B" in offers[0].supplier_name

    ev = corroborate_supplier_policy_html(
        "<html><body><p>Free shipping on orders above ₹999. Full B2B GST invoice issued with GSTIN.</p></body></html>",
        "https://robu.in/shipping-policy/",
        "robu.in",
    )
    fields = {e.field_name: e for e in ev}
    assert fields["shipping"].verification_status == EvidenceStatus.CORROBORATED
    assert fields["gst"].verification_status == EvidenceStatus.CORROBORATED


@pytest.mark.asyncio
async def test_deep_market_scan_concurrent_shopify_amazon_offers_and_policy(monkeypatch):
    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        target_url = request.url.params.get("url", "")
        if path == "/account":
            return httpx.Response(200, json={"credits_left": 50000, "concurrency": 8})
        if path == "/google":
            return httpx.Response(
                200,
                json={"organic_results": [{"link": "https://robocraze.com/products/esp32-38pin"}]},
            )
        if path == "/google_shopping":
            return httpx.Response(
                200,
                json={"shopping_results": [{"link": "https://robu.in/product/esp32-38pin/"}]},
            )
        if path == "/amazon/search":
            return httpx.Response(200, json={"results": [{"asin": "B0TESTESP32"}]})
        if path == "/amazon/product":
            return httpx.Response(
                200,
                json={"title": "ESP32-WROOM-32 38-Pin Board", "price": "499.00", "availability_status": "In stock"},
            )
        if path == "/amazon/offers":
            return httpx.Response(
                200,
                json={"offers": [{"seller": "Cloudtail B2B", "price": "479.00", "availability": "In stock"}]},
            )
        if path == "/scrape":
            if target_url.endswith(".json"):
                return httpx.Response(
                    200,
                    text=json.dumps(
                        {
                            "product": {
                                "id": 101,
                                "title": "ESP32-WROOM-32 38-Pin Development Board",
                                "variants": [{"sku": "RC-ESP32-38", "price": "440.00", "available": True}],
                            }
                        }
                    ),
                )
            if "shipping-policy" in target_url:
                return httpx.Response(
                    200,
                    text="<html><body>Free shipping above ₹999. GST invoice available.</body></html>",
                )
            return httpx.Response(
                200,
                text=(
                    '<html><head><script type="application/ld+json">'
                    '{"@type":"Product","name":"ESP32-WROOM-32 38-Pin Board","offers":{"@type":"Offer","price":"449.00","availability":"https://schema.org/InStock"}}'
                    "</script></head><body>Inclusive of GST</body></html>"
                ),
            )
        return httpx.Response(404)

    orig_async = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig_async(transport=httpx.MockTransport(handle), **kw))

    client = ScrapingdogClient(credit_budget=500)
    client.api_key = "mocked-live-key"
    reqs = [
        RequirementSpec(id="r1", item_name="ESP32-WROOM-32 38-pin", quantity=5, hard_specs={"pin_count": 38}),
        RequirementSpec(id="r2", item_name="ESP32-WROOM-32 38-pin Spare", quantity=2, hard_specs={"pin_count": 38}),
    ]
    events = []
    offers_by_req, _, tel = await ResearchOrchestrator(client=client).research_requirements(
        reqs,
        ProjectConstraints(),
        emit=lambda ev, payload: events.append((ev, payload)),
        depth="deep_market_scan",
    )
    assert len(offers_by_req["r1"]) >= 3
    assert tel.by_endpoint.get("/amazon/offers", 0) >= 1
    assert tel.by_endpoint.get("/google_shopping", 0) >= 1
    assert any(ev == "policy_corroborated" for ev, _ in events)


def test_plan_visual_proof_pack_endpoint(monkeypatch):
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"fake-png-body"

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/screenshot":
            return httpx.Response(200, content=png_bytes, headers={"content-type": "image/png"})
        return httpx.Response(404)

    orig_async = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig_async(transport=httpx.MockTransport(handle), **kw))
    monkeypatch.setattr(ScrapingdogClient, "has_api_key", property(lambda self: True))

    with TestClient(app) as client:
        demo = client.post("/api/v1/projects/load-demo?include_quotation=false").json()
        pid = demo["project_id"]
        proj = client.get(f"/api/v1/projects/{pid}").json()
        plan_id = proj["optimisation"]["plans"][0]["id"]

        # Monkeypatch ScrapingdogClient.api_key via settings
        from app.config import get_settings
        monkeypatch.setattr(get_settings(), "scrapingdog_api_key", "mock-sd-key")

        stale = client.post(f"/api/v1/projects/{pid}/plans/stale-plan-id/screenshots")
        assert stale.status_code == 409

        ok = client.post(f"/api/v1/projects/{pid}/plans/{plan_id}/screenshots")
        assert ok.status_code == 200
        data = ok.json()
        assert data["plan_id"] == plan_id
        assert len(data["proofs"]) >= 1
        assert data["proofs"][0]["image_data_url"].startswith("data:image/png;base64,")
        assert data["credits_consumed"] == 5 * len(data["proofs"])


@pytest.mark.asyncio
async def test_google_goto_flipkart_immersive_and_maps_places_reviews(monkeypatch):
    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        target_url = request.url.params.get("url", "")
        if path == "/account":
            return httpx.Response(200, json={"remainingApiCredits": 50000, "concurrency_limit": 8})
        if path == "/google":
            return httpx.Response(
                200,
                json={"organic_results": [{"google_goto_link": "https://www.google.com/goto?url=robu", "link": "https://www.google.com/goto?url=robu"}]},
            )
        if path == "/google_goto":
            return httpx.Response(200, json={"redirect_url": "https://robu.in/product/esp32-38pin/"})
        if path == "/google_shopping":
            return httpx.Response(
                200,
                json={
                    "shopping_results": [
                        {
                            "title": "ESP32-WROOM-32 38-Pin Board",
                            "link": "https://www.google.com/goto?url=shop1",
                            "immersive_product_page_token": "tok_esp32_123",
                        }
                    ]
                },
            )
        if path == "/google_immersive_product":
            return httpx.Response(
                200,
                json={
                    "product_results": {
                        "title": "ESP32-WROOM-32 38-Pin Development Board",
                        "stores": [
                            {
                                "name": "ElectronicsComp",
                                "link": "https://electronicscomp.com/esp32-38pin",
                                "price": "₹435.00",
                                "shipping": "Free delivery",
                            }
                        ],
                    }
                },
            )
        if path == "/flipkart/search":
            return httpx.Response(
                200,
                json={"search_results": [{"title": "ESP32 38-Pin DevKit", "url": "https://www.flipkart.com/esp32-38pin/p/itm123", "pid": "FK123"}]},
            )
        if path == "/flipkart/product":
            return httpx.Response(
                200,
                json={"product_title": "ESP32-WROOM-32 38-Pin DevKit", "current_price": "₹459.00", "in_stock": True, "seller": "Flipkart Assured"},
            )
        if path == "/amazon/search":
            return httpx.Response(200, json={"results": []})
        if path == "/scrape":
            if "shipping-policy" in target_url:
                return httpx.Response(200, text="<html><body>Free shipping above ₹999. GST invoice supported.</body></html>")
            return httpx.Response(
                200,
                text='<html><script type="application/ld+json">{"@type":"Product","name":"ESP32-WROOM-32 38Pin Board","offers":{"@type":"Offer","price":"449.00","availability":"InStock"}}</script><body>Inclusive of GST</body></html>',
            )
        if path == "/google_maps":
            return httpx.Response(
                200,
                json={"search_results": [{"title": "Jaipur Robotics Hub", "address": "MI Road, Jaipur", "phone": "0141-2345678", "rating": 4.7, "reviews_count": 42, "place_id": "pl_1", "data_id": "0x396db:0x123"}]},
            )
        if path == "/google_maps/places":
            return httpx.Response(
                200,
                json={"place_results": {"title": "Jaipur Robotics Hub", "address": "MI Road, Jaipur", "phone": "0141-2345678", "website": "https://jaipurrobotics.example", "open_state": "Open ⋅ Closes 8 PM", "rating": 4.7}},
            )
        if path == "/google_maps/reviews":
            return httpx.Response(
                200,
                json={"reviews": [{"user": {"name": "Amit Sharma"}, "rating": 5, "date": "2 weeks ago", "snippet": "Genuine GST bills and fast counter pickup."}]},
            )
        return httpx.Response(404)

    orig_async = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig_async(transport=httpx.MockTransport(handle), **kw))

    # 1. ResearchOrchestrator with Google Goto + Flipkart + Google Immersive Product
    client = ScrapingdogClient(credit_budget=500)
    client.api_key = "mocked-key"
    req = RequirementSpec(id="r1", item_name="ESP32-WROOM-32 38-Pin", quantity=4, hard_specs={"pin_count": 38})
    offers_by_req, _, tel = await ResearchOrchestrator(client=client).research_requirements(
        [req], ProjectConstraints(), depth="deep_market_scan"
    )
    domains = {o.supplier_domain for o in offers_by_req["r1"]}
    assert "robu.in" in domains
    assert "flipkart.com" in domains
    assert "electronicscomp.com" in domains
    assert tel.by_endpoint.get("/google_goto", 0) >= 1
    assert tel.by_endpoint.get("/flipkart/product", 0) >= 1
    assert tel.by_endpoint.get("/google_immersive_product", 0) == 1

    # 2. Maps Search + Places + Reviews routes
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "scrapingdog_api_key", "mocked-key")
    with TestClient(app) as api_client:
        local = api_client.get("/api/v1/suppliers/local?query=Robotics+Jaipur")
        assert local.status_code == 200
        sup = local.json()["suppliers"][0]
        assert sup["data_id"] == "0x396db:0x123"
        assert sup["reviews_count"] == 42

        details = api_client.get("/api/v1/suppliers/local/details?data_id=0x396db:0x123&place_id=pl_1")
        assert details.status_code == 200
        body = details.json()
        assert body["credits_consumed"] == 15
        assert body["place"]["open_state"] == "Open ⋅ Closes 8 PM"
        assert body["reviews"][0]["author"] == "Amit Sharma"


@pytest.mark.asyncio
async def test_google_url_wrapper_filtered_and_item_progress_emitted(monkeypatch):
    scraped_urls = []

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        target_url = request.url.params.get("url", "")
        if path == "/account":
            return httpx.Response(200, json={"remainingApiCredits": 50000, "concurrency_limit": 8})
        if path == "/google":
            return httpx.Response(
                200,
                json={
                    "organic_results": [
                        {"link": "https://www.google.com/url?opi=89978449&url=CAESowEBxCJF..."},
                        {"link": "https://www.google.com/url?q=https://robocraze.com/products/esp32-devkit"},
                    ]
                },
            )
        if path == "/google_goto":
            # Simulate failed/empty goto resolution so wrapper relies on plain url=/q= or drops opaque token
            return httpx.Response(200, json={"redirect_url": ""})
        if path in {"/amazon/search", "/flipkart/search", "/google_shopping"}:
            return httpx.Response(200, json={"results": []})
        if path == "/scrape":
            scraped_urls.append(target_url)
            return httpx.Response(
                200,
                text=json.dumps(
                    {
                        "product": {
                            "id": 99,
                            "title": "ESP32-WROOM-32 38-Pin Development Board",
                            "variants": [{"sku": "RC-99", "price": "399.00", "available": True}],
                        }
                    }
                ),
            )
        return httpx.Response(404)

    orig_async = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig_async(transport=httpx.MockTransport(handle), **kw))

    client = ScrapingdogClient(credit_budget=500)
    client.api_key = "mocked-key"
    req = RequirementSpec(id="r1", item_name="ESP32-WROOM-32 38-pin", quantity=2, hard_specs={"pin_count": 38})
    events = []
    offers_by_req, _, _ = await ResearchOrchestrator(client=client).research_requirements(
        [req],
        ProjectConstraints(),
        emit=lambda ev, payload: events.append((ev, payload)),
        depth="standard",
    )
    assert all("google.com/url" not in u for u in scraped_urls)
    assert any("robocraze.com" in u for u in scraped_urls)
    assert len(offers_by_req["r1"]) >= 1
    progress_events = [p for ev, p in events if ev == "item_progress"]
    assert len(progress_events) >= 2
    assert progress_events[-1]["completed"] == 1
    assert progress_events[-1]["total"] == 1


def test_html_contact_rating_and_explicit_delivery_extraction():
    html = """
    <html>
      <head>
        <script type="application/ld+json">
          {
            "@type": "Product",
            "name": "ESP32-WROOM-32 38-Pin Development Board",
            "aggregateRating": {"@type": "AggregateRating", "ratingValue": "4.6", "reviewCount": "128"},
            "offers": {"@type": "Offer", "price": "419.00", "availability": "https://schema.org/InStock"}
          }
        </script>
      </head>
      <body>
        <p>Inclusive of GST. Estimated delivery in 2-4 business days across India.</p>
        <footer>
          <a href="mailto:support@robu.in">support@robu.in</a>
          <a href="tel:+919876543210">+91 9876543210</a>
        </footer>
      </body>
    </html>
    """
    offer = parse_product_html_to_offer(html, "https://robu.in/product/esp32-38pin/", "req1")
    assert offer is not None
    assert offer.supplier_email == "support@robu.in"
    assert offer.supplier_phone == "+919876543210"
    assert offer.supplier_rating == 4.6
    assert offer.supplier_reviews_count == 128
    assert offer.estimated_delivery_days == 4
    deliv_ev = [e for e in offer.evidence if e.field_name == "delivery_estimate"]
    assert len(deliv_ev) == 1
    assert deliv_ev[0].verification_status == EvidenceStatus.CONFIRMED


def test_dismiss_hard_rejected_offer_and_supplier_trust_route(monkeypatch):
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/google_maps":
            return httpx.Response(
                200,
                json={"search_results": [{"title": "Robu.in (Macfos Ltd)", "address": "Pune, Maharashtra", "phone": "+91 20 6764 1111", "rating": 4.5, "reviews_count": 310, "place_id": "p1", "data_id": "d1"}]},
            )
        if request.url.path == "/google_maps/places":
            return httpx.Response(
                200,
                json={"place_results": {"title": "Robu.in (Macfos Ltd)", "address": "Pune, Maharashtra", "phone": "+91 20 6764 1111", "rating": 4.5, "reviews_count": 310, "open_state": "Open"}},
            )
        if request.url.path == "/google_maps/reviews":
            return httpx.Response(
                200,
                json={"reviews": [{"user": {"name": "Rohan K"}, "rating": 5, "date": "1 week ago", "snippet": "Authentic electronics components with GST bill."}]},
            )
        return httpx.Response(404)

    orig_async = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: orig_async(transport=httpx.MockTransport(handle), **kw))

    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "scrapingdog_api_key", "mocked-key")

    with TestClient(app) as client:
        demo = client.post("/api/v1/projects/load-demo?include_quotation=false").json()
        pid = demo["project_id"]
        proj = client.get(f"/api/v1/projects/{pid}").json()
        first_offer_id = next(iter(proj["matches_by_offer"].keys()))

        # Dismiss offer via override endpoint
        dismissed = client.post(
            f"/api/v1/projects/{pid}/offers/{first_offer_id}/override",
            json={"dismissed": True, "reason": "Removed by buyer in matrix"},
        )
        assert dismissed.status_code == 200
        assert dismissed.json()["user_dismissed"] is True

        # Restore offer
        restored = client.post(
            f"/api/v1/projects/{pid}/offers/{first_offer_id}/override",
            json={"dismissed": False, "approved": True, "reason": "Buyer restored"},
        )
        assert restored.status_code == 200
        assert restored.json()["user_dismissed"] is False
        assert restored.json()["user_override_approved"] is True

        # Verify on-demand supplier trust endpoint
        trust = client.post(
            "/api/v1/suppliers/trust",
            json={"supplier_name": "Robu.in (Macfos Ltd)", "supplier_domain": "robu.in"},
            headers={"X-SourcePilot-Credit-Consent": "true"},
        )
        assert trust.status_code == 200
        tb = trust.json()
        assert tb["found"] is True
        assert tb["credits_consumed"] == 20
        assert tb["place"]["rating"] == 4.5
        assert tb["reviews"][0]["author"] == "Rohan K"

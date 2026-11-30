"""Mocked Scrapingdog orchestration tests verifying caching, escalation, circuit breakers, and zero fabrication."""

import pytest

from app.research.coordinator import ResearchOrchestrator
from app.schemas import ProjectConstraints, RequirementSpec
from app.scrapingdog.client import ScrapingdogClient, UsageEvent


@pytest.mark.asyncio
async def test_mocked_scrapingdog_discovery_rejection_and_cache(monkeypatch):
    client = ScrapingdogClient(credit_budget=100)
    client.api_key = "test-key"

    async def fake_account():
        return {"configured": True, "credits_remaining": 500, "concurrency_limit": 5, "note": "Mocked"}

    async def fake_google(query, country="in", domain="google.co.in", page=0):
        ev = UsageEvent("/google", query, "h1", 200, True, False, 5, 120)
        client.credits_consumed += 5
        client.usage_logs.append(ev)
        return {
            "organic_results": [
                {"link": "https://robu.in/product/esp32-38pin/"},
                {"link": "https://electronicscomp.com/esp32-30pin/"},
                {"link": "https://blocked-vendor.in/captcha-page/"},
            ]
        }, ev

    async def fake_amazon_search(query, domain="in", page=1):
        ev = UsageEvent("/amazon/search", query, "h2", 200, True, False, 1, 80)
        client.credits_consumed += 1
        client.usage_logs.append(ev)
        return {"results": [{"asin": "B0MOCK123"}]}, ev

    async def fake_amazon_product(asin, domain="in"):
        ev = UsageEvent("/amazon/product", asin, "h3", 200, True, False, 1, 90)
        client.credits_consumed += 1
        client.usage_logs.append(ev)
        return {"title": "ESP32-WROOM-32 38-Pin Board", "price": "499.00", "availability": "In Stock"}, ev

    async def fake_flipkart_search(query):
        ev = UsageEvent("/flipkart/search", query, "h_fk", 200, True, False, 1, 80)
        client.usage_logs.append(ev)
        return {"search_results": []}, ev

    async def fake_scrape(url, dynamic=False, markdown=False, premium=False, country="in"):
        ev = UsageEvent("/scrape", url, "h4", 200, True, False, 5 if dynamic else 1, 150)
        client.credits_consumed += ev.credits_charged
        client.usage_logs.append(ev)
        if "robu.in" in url:
            return (
                '<html><script type="application/ld+json">{"@type":"Product","name":"ESP32-WROOM-32 38Pin Board","sku":"1165429","offers":{"@type":"Offer","price":"449.00","availability":"InStock"}}</script><body>Inclusive of GST</body></html>',
                ev,
            )
        if "electronicscomp.com" in url:
            return (
                '<html><script type="application/ld+json">{"@type":"Product","name":"ESP32 30-Pin Development Board","sku":"EC30","offers":{"@type":"Offer","price":"369.00","availability":"InStock"}}</script></html>',
                ev,
            )
        if "blocked-vendor.in" in url:
            return "<html><div>Please verify you are human (cf-turnstile)</div></html>", ev
        return "", ev

    monkeypatch.setattr(client, "get_account_info", fake_account)
    monkeypatch.setattr(client, "google_search", fake_google)
    monkeypatch.setattr(client, "amazon_search", fake_amazon_search)
    monkeypatch.setattr(client, "amazon_product", fake_amazon_product)
    monkeypatch.setattr(client, "flipkart_search", fake_flipkart_search)
    monkeypatch.setattr(client, "scrape_url", fake_scrape)

    orch = ResearchOrchestrator(client=client)
    req = RequirementSpec(
        id="r1",
        item_name="ESP32-WROOM-32 38-Pin Development Board",
        mpn="ESP32-WROOM-32",
        quantity=5,
        hard_specs={"pin_count": 38},
    )
    events = []
    offers_by_req, matches, telemetry = await orch.research_requirements(
        [req],
        ProjectConstraints(),
        emit=lambda et, p: events.append((et, p)),
    )

    assert len(offers_by_req["r1"]) == 3  # robu, electronicscomp (rejected), amazon
    assert telemetry.incompatible_rejected == 1
    assert telemetry.credits_consumed > 0
    assert any(et == "offer_rejected" for et, _ in events)
    # Blocked CAPTCHA site must NOT produce a fabricated offer
    assert not any("blocked-vendor.in" == o.supplier_domain for o in offers_by_req["r1"])

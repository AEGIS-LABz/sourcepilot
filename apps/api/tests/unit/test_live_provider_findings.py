"""Regressions for issues discovered with real provider responses."""
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.scrapingdog.client import ScrapingdogClient, ScrapingdogCreditBudgetExceeded, UsageEvent, estimate_request_credits
from app.security.guards import redact_provider_secrets


@pytest.mark.parametrize("target", [
    "https://api.provider.example/goto?api_key=rotated-secret&url=https://supplier.example",
    "https://provider.example?url=https%3A%2F%2Fprovider.example%3Fapi_key%3Drotated-secret%26url%3Dproduct",
])
def test_provider_redirect_queries_never_enter_telemetry_with_credentials(target):
    event = UsageEvent("/google_goto", target, "hash", 200, True, False, 0, 1)
    assert "rotated-secret" not in event.query_or_url
    assert "[REDACTED]" in event.query_or_url


def test_recursive_redaction_covers_legacy_records_and_current_secret(monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "gemini_api_key", "current-provider-secret")
    original = {"logs":[{"target":"https://provider.example/?api_key=old-key&url=product", "error":"current-provider-secret"}],"credits":10,"success":True}
    safe = redact_provider_secrets(original)
    assert "old-key" not in json.dumps(safe)
    assert "current-provider-secret" not in json.dumps(safe)
    assert safe["credits"] == 10 and safe["success"] is True
    assert "old-key" in original["logs"][0]["target"]  # No mutation of decoded input.


@pytest.mark.parametrize("key,params,expected", [
    ("/scrape_static", {"country":"in"}, 10),
    ("/scrape_dynamic", {"country":"in"}, 10),
    ("/scrape_dynamic_premium", {"country":"in"}, 25),
    ("/scrape_static", {}, 1),
    ("/flipkart/search", {}, 5),
    ("/amazon/offers", {}, 5),
])
def test_reservations_include_geotargeting_and_published_endpoint_bounds(key, params, expected):
    assert estimate_request_credits(key, params) == expected


@pytest.mark.asyncio
async def test_country_scrape_cannot_dispatch_against_a_one_credit_assumption(monkeypatch):
    dispatched = []
    original = httpx.AsyncClient
    def response(request):
        dispatched.append(request)
        return httpx.Response(200, text="<html>product</html>")
    monkeypatch.setattr(httpx,"AsyncClient",lambda **kwargs:original(transport=httpx.MockTransport(response),**kwargs))
    client = ScrapingdogClient(credit_budget=9)
    client.api_key = "test-only"
    with pytest.raises(ScrapingdogCreditBudgetExceeded):
        await client.scrape_url("https://supplier.example/product",country="in")
    assert not dispatched


@pytest.mark.asyncio
async def test_successful_request_does_not_fabricate_a_known_provider_invoice(monkeypatch):
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx,"AsyncClient",lambda **kwargs:original(transport=httpx.MockTransport(lambda request:httpx.Response(200,text="<html>product</html>")),**kwargs))
    client = ScrapingdogClient(credit_budget=10)
    client.api_key = "test-only"
    client.before_dispatch = AsyncMock(return_value="reservation")
    client.after_dispatch = AsyncMock()
    _, event = await client.scrape_url("https://supplier.example/product",country="in")
    assert event.success and event.credits_charged == 10
    client.before_dispatch.assert_awaited_once_with(10)
    client.after_dispatch.assert_awaited_once_with("reservation",None,"success_estimated")

import asyncio

import httpx
import pytest

from app.scrapingdog.client import ScrapingdogClient, ScrapingdogCreditBudgetExceeded
from app.security.guards import SecurityValidationError, validate_public_url


@pytest.mark.parametrize("host", ["10.0.0.1", "169.254.169.254", "192.168.1.1", "[fd00::1]", "[::ffff:127.0.0.1]", "2130706433", "0x7f000001", "127.1", "0177.0.0.1"])
def test_private_literals_rejected_even_without_dns(host):
    with pytest.raises(SecurityValidationError):
        validate_public_url(f"https://{host}/private", resolve_dns=False)


@pytest.mark.asyncio
async def test_parallel_requests_reserve_budget_before_dispatch(monkeypatch):
    actual_client = httpx.AsyncClient
    dispatched = []
    async def respond(request):
        dispatched.append(request)
        await asyncio.sleep(.02)
        return httpx.Response(200, json={"search_results": []})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: actual_client(transport=httpx.MockTransport(respond), **kwargs))
    client = ScrapingdogClient(credit_budget=5)
    client.api_key = "offline-only"
    results = await asyncio.gather(client.google_maps("audit one"), client.google_maps("audit two"), return_exceptions=True)
    assert len(dispatched) == 1
    assert client.credits_consumed == 5
    assert sum(isinstance(r, ScrapingdogCreditBudgetExceeded) for r in results) == 1


def test_requested_budget_cannot_override_server_maximum():
    client = ScrapingdogClient(credit_budget=10**9)
    assert client.credit_budget <= client.settings.scrapingdog_run_credit_budget

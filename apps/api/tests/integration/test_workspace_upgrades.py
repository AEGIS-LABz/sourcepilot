"""Workspace edits, human approvals, strategy overrides and paid utility boundaries."""

import struct
import zlib
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.scrapingdog.client import ScrapingdogClient, UsageEvent


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def demo(client):
    response = client.post("/api/v1/projects/load-demo?include_quotation=false")
    assert response.status_code == 200
    return response.json()["project_id"]


def test_draft_edits_approval_persistence_and_project_isolation(client):
    pid = demo(client)
    other = demo(client)
    draft = client.post(f"/api/v1/projects/{pid}/actions/generate", json={"draft_type": "rfq"}).json()
    path = f"/api/v1/projects/{pid}/actions/{draft['id']}"
    approved = client.patch(path, json={"body_markdown": "Please confirm stock and shipping.", "user_approved": True})
    assert approved.status_code == 200
    assert approved.json()["user_approved"] is True
    saved = client.get(f"/api/v1/projects/{pid}").json()["action_drafts"][0]
    assert saved["body_markdown"] == "Please confirm stock and shipping."
    assert saved["user_approved"] is True
    edited = client.patch(path, json={"subject": "Revised RFQ"})
    assert edited.json()["user_approved"] is False
    assert client.patch(f"/api/v1/projects/{other}/actions/{draft['id']}", json={"user_approved": True}).status_code == 404
    assert client.patch(f"/api/v1/projects/missing/actions/{draft['id']}", json={"user_approved": True}).status_code == 404
    assert client.patch(path, json={"body_markdown": ""}).status_code == 422
    assert client.patch(path, json={"unexpected": True}).status_code == 422


def test_weight_override_retains_strategies_hard_rules_and_totals(client):
    pid = demo(client)
    before = client.get(f"/api/v1/projects/{pid}").json()
    response = client.post(f"/api/v1/projects/{pid}/optimise", json={"weights": {
        "cost": 5, "suppliers": 0, "evidence": 0, "speed": 0,
    }})
    assert response.status_code == 200
    data = response.json()
    balanced = next(p for p in data["plans"] if p["strategy_name"] == "balanced_pareto")
    cheapest = next(p for p in data["plans"] if p["strategy_name"] == "cheapest_complete")
    assert balanced["is_recommended"]
    assert data["applied_weights"]["cost"] == 5
    assert balanced["total_known_cost_paise"] == cheapest["total_known_cost_paise"]
    assert balanced["total_known_cost_paise"] <= before["constraints"]["budget_paise"]
    assert balanced["supplier_count"] <= before["constraints"]["max_suppliers"]
    assert all(before["matches_by_offer"][line["offer_id"]]["match_status"] != "incompatible" for line in balanced["line_items"])
    assert balanced["total_known_cost_paise"] == balanced["total_items_cost_paise"] + balanced["total_shipping_paise"]
    assert client.get(f"/api/v1/projects/{pid}").json()["optimisation"]["optimisation_run_id"] == data["optimisation_run_id"]
    for weights in ({"cost": -1}, {"speed": 1000001}, {"typo": 1}, {"cost": 0, "suppliers": 0, "evidence": 0, "speed": 0}):
        assert client.post(f"/api/v1/projects/{pid}/optimise", json={"weights": weights}).status_code == 422


def test_edit_requirements_rematches_and_invalidates_derived_plans(client):
    pid = demo(client)
    detail = client.get(f"/api/v1/projects/{pid}").json()
    client.post(f"/api/v1/projects/{pid}/actions/generate", json={"draft_type": "rfq"})
    requirements = detail["requirements"]
    pin_req = next(r for r in requirements if r["hard_specs"].get("pin_count") == 38)
    pin_req["hard_specs"]["pin_count"] = 30
    pin_req["item_name"] = "ESP32 30-pin board"
    response = client.put(f"/api/v1/projects/{pid}/requirements", json={"requirements": requirements, "constraints": detail["constraints"]})
    assert response.status_code == 200
    assert response.json()["estimated_credits"] == len(requirements) * 18
    updated = client.get(f"/api/v1/projects/{pid}").json()
    assert updated["optimisation"] is None
    assert updated["action_drafts"] == []
    originally_exact = [o["id"] for o in detail["offers_by_req"][pin_req["id"]] if o["extracted_specs"].get("pin_count") == 38]
    assert originally_exact
    assert all(updated["matches_by_offer"][oid]["match_status"] == "incompatible" for oid in originally_exact)
    assert client.put(f"/api/v1/projects/{pid}/requirements", json={"requirements": [], "constraints": detail["constraints"]}).status_code == 422
    assert client.put(f"/api/v1/projects/{pid}/requirements", json={"requirements": [requirements[0], requirements[0]], "constraints": detail["constraints"]}).status_code == 422


def usage(endpoint, success=True):
    return UsageEvent(endpoint, "mock", "hash", 200 if success else 503, success, False, 5 if success else 0, 1)


def test_utilities_unconfigured_missing_and_failed(client, monkeypatch):
    pid = demo(client)
    detail = client.get(f"/api/v1/projects/{pid}").json()
    offer = next(iter(detail["offers_by_req"].values()))[0]
    path = f"/api/v1/projects/{pid}/offers/{offer['id']}/screenshot"
    monkeypatch.setattr(ScrapingdogClient, "has_api_key", property(lambda self: False))
    assert client.post(path).status_code == 503
    assert client.get("/api/v1/suppliers/local?query=electronics+Jaipur").status_code == 503
    assert client.post(f"/api/v1/projects/{pid}/offers/missing/screenshot").status_code == 404
    assert client.post(f"/api/v1/projects/missing/offers/{offer['id']}/screenshot").status_code == 404
    assert client.get("/api/v1/suppliers/local?query=%20%20%20").status_code == 422
    monkeypatch.setattr(ScrapingdogClient, "has_api_key", property(lambda self: True))
    monkeypatch.setattr(ScrapingdogClient, "screenshot", AsyncMock(return_value=(None, usage("/screenshot", False))))
    monkeypatch.setattr(ScrapingdogClient, "google_maps", AsyncMock(return_value=(None, usage("/google_maps", False))))
    assert client.post(path).status_code == 502
    assert client.get("/api/v1/suppliers/local?query=electronics+Jaipur").status_code == 502


def png_bytes():
    def chunk(kind, content):
        return struct.pack(">I", len(content)) + kind + content + struct.pack(">I", zlib.crc32(kind + content))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff")) + chunk(b"IEND", b"")


def test_mocked_screenshot_and_maps_routes(client, monkeypatch):
    pid = demo(client)
    offer = next(iter(client.get(f"/api/v1/projects/{pid}").json()["offers_by_req"].values()))[0]
    monkeypatch.setattr(ScrapingdogClient, "has_api_key", property(lambda self: True))
    capture = AsyncMock(return_value=(png_bytes(), usage("/screenshot")))
    maps = AsyncMock(return_value=({"search_results": [{"title": "City Electronics", "address": "Jaipur", "reviews_link": "https://api.scrapingdog.com/?api_key=SECRET"}]}, usage("/google_maps")))
    monkeypatch.setattr(ScrapingdogClient, "screenshot", capture)
    monkeypatch.setattr(ScrapingdogClient, "google_maps", maps)
    screenshot = client.post(f"/api/v1/projects/{pid}/offers/{offer['id']}/screenshot")
    assert screenshot.status_code == 200
    assert screenshot.content == png_bytes()
    assert screenshot.headers["content-type"] == "image/png"
    assert screenshot.headers["x-credits-consumed"] == "5"
    capture.assert_awaited_once_with(offer["offer_url"])
    result = client.get("/api/v1/suppliers/local?query=electronics+Jaipur")
    assert result.status_code == 200
    assert result.json()["credits_consumed"] == 5
    assert result.json()["suppliers"][0]["phone"] is None
    assert "SECRET" not in result.text


@pytest.mark.asyncio
async def test_requirement_edits_preserve_immutable_optimisation_history():
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from app.db.store import Base, OptimisationSnapshotRow, ProjectStore
    from app.fixtures.demo_data import build_demo_dataset
    from app.optimiser.solver import optimise_procurement

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        store = ProjectStore(session)
        reqs, constraints, offers, matches = build_demo_dataset()
        await store.create_project("history", "History", "demo", reqs, constraints, [])
        await store.save_optimisation(optimise_procurement("history", reqs, offers, matches, constraints))
        assert await store.get_latest_optimisation("history") is not None
        reqs[0].quantity += 1
        await store.update_requirements("history", reqs, constraints)
        assert await store.get_latest_optimisation("history") is None
        assert len((await session.execute(select(OptimisationSnapshotRow))).scalars().all()) == 1
    await engine.dispose()


@pytest.mark.asyncio
async def test_binary_client_maps_accounting_cache_and_ssrf(monkeypatch):
    client = ScrapingdogClient(credit_budget=10)
    client.api_key = "secret-test-key"
    async def fake_get(self, url, params):
        if url.endswith("/screenshot"):
            assert params["format"] == "png"
            return httpx.Response(200, content=png_bytes())
        assert url.endswith("/google_maps")
        assert params["query"] == "electronics Jaipur"
        return httpx.Response(200, json={"search_results": []})
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    image, event = await client.screenshot("https://example.com/offer")
    assert image == png_bytes() and event.credits_charged == 5
    _, cached = await client.screenshot("https://example.com/offer")
    assert cached.cache_hit and cached.credits_charged == 0
    data, event = await client.google_maps("electronics Jaipur")
    assert data == {"search_results": []} and event.credits_charged == 5
    assert client.credits_consumed == 10
    from app.security.guards import SecurityValidationError
    with pytest.raises(SecurityValidationError):
        await client.screenshot("http://127.0.0.1/private")


def test_read_only_demo_comparison(client):
    response = client.get("/api/v1/benchmarks/demo")
    assert response.status_code == 200
    assert response.json()["is_demo_cached"] is True
    assert response.json()["scenario"] == "pilot_batch"
    opt = response.json()["optimisation"]
    cheapest = next(p for p in opt["plans"] if p["strategy_name"] == "cheapest_complete")
    assert opt["naive_baseline_details"]["total_paise"] == 420500
    assert cheapest["total_known_cost_paise"] == 412200
    assert all(line["required_quantity"] == 1 for line in cheapest["line_items"])
    assert client.get("/api/v1/benchmarks/demo?scenario=invalid").status_code == 422

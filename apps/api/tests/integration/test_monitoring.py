"""Saved source history, opt-in alert boundaries and ownership without providers."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
import uuid

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.v1.monitoring import router, get_store
from app.db.base import Base
from app.db.monitoring import MonitoringStore, record_research_observations
from app.db.store import ProjectStore
from app.fixtures.demo_data import build_demo_dataset
from app.schemas import MatchStatus, StockStatus


@pytest.fixture
async def setup():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        store = ProjectStore(session, workspace_id="monitor-owner")
        reqs, constraints, offers, matches = build_demo_dataset()
        project_id = str(uuid.uuid4())
        await store.create_project(project_id, "Observed sources", "nl_extract", reqs, constraints, [])
        await store.save_research_results(project_id, offers, matches, None)
        application = FastAPI()
        application.include_router(router)
        async def current_store():
            yield store
        application.dependency_overrides[get_store] = current_store
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test") as client:
            yield client, store, project_id, reqs, offers, matches, application
    await engine.dispose()


def live_offer(reqs, offers, matches):
    offer = next(offer for offer in offers[reqs[0].id] if matches[offer.id].match_status == MatchStatus.EXACT_MATCH).model_copy(deep=True)
    offer.is_demo_cached = False
    offer.retrieved_at = datetime.now(timezone.utc)
    offer.unit_pack_price_paise = 20000
    offer.pack_size = 2
    offer.stock_status = StockStatus.UNKNOWN
    for field in offer.evidence:
        field.extraction_method = "json_ld"
        field.retrieved_at = offer.retrieved_at
    return offer


async def test_watch_routes_require_explicit_consent_and_never_spend_credits(setup):
    client, store, pid, reqs, offers, matches, _ = setup
    endpoint = f"/api/v1/projects/{pid}/watches"
    body = {"requirement_id": reqs[0].id, "notify_in_stock": True, "consent": True, "credit_cap": 0}
    assert (await client.post(endpoint, json={key: value for key, value in body.items() if key != "consent"})).status_code == 422
    assert (await client.post(endpoint, json={**body, "credit_cap": 5})).status_code == 422
    assert (await client.post(endpoint, json={**body, "consent": 1})).status_code == 422
    assert (await client.post(endpoint, json={**body, "consent": False})).status_code == 422
    assert (await client.post(endpoint, json={**body, "notify_in_stock": False})).status_code == 422
    assert (await client.post(endpoint, json={**body, "requirement_id": "missing"})).status_code == 422
    created = await client.post(endpoint, json=body)
    assert created.status_code == 201
    wid = created.json()["id"]
    assert (await client.patch(endpoint + f"/{wid}", json={"enabled": False})).status_code == 200
    listed = (await client.get(endpoint)).json()
    assert listed["watches"][0]["enabled"] is False
    assert listed["monitoring_credits"] == 0 and listed["refresh_mode"] == "saved_research_only"
    assert await record_research_observations(store, pid, offers) == 0
    assert (await client.get(f"/api/v1/projects/{pid}/observations")).json()["observations"] == []
    assert (await client.delete(endpoint + f"/{wid}")).status_code == 200
    assert (await client.get(endpoint)).json()["watches"] == []


async def test_real_observations_threshold_crossings_and_idempotence(setup):
    client, store, pid, reqs, offers, matches, _ = setup
    endpoint = f"/api/v1/projects/{pid}/watches"
    await client.post(endpoint, json={"requirement_id": reqs[0].id, "unit_price_below_paise": 10000,
        "notify_in_stock": True, "credit_cap": 0, "consent": True})
    offer = live_offer(reqs, offers, matches)
    assert await record_research_observations(store, pid, {reqs[0].id: [offer]}) == 1
    assert await record_research_observations(store, pid, {reqs[0].id: [offer]}) == 0
    data = (await client.get(endpoint)).json()
    assert len(data["notifications"]) == 1
    assert data["notifications"][0]["events"] == ["listed_unit_price_at_or_below_threshold"]
    # A two-pack at 20001 paise is above 10000 per unit. Do not round it into a match.
    offer.retrieved_at += timedelta(seconds=1)
    offer.unit_pack_price_paise = 20001
    await record_research_observations(store, pid, {reqs[0].id: [offer]})
    assert len((await client.get(endpoint)).json()["notifications"]) == 1
    offer.retrieved_at += timedelta(seconds=1)
    offer.unit_pack_price_paise = 19000
    offer.stock_status = StockStatus.IN_STOCK
    await record_research_observations(store, pid, {reqs[0].id: [offer]})
    data = (await client.get(endpoint)).json()
    assert len(data["notifications"]) == 2
    assert set(data["notifications"][0]["events"]) == {"listed_unit_price_at_or_below_threshold", "observed_in_stock"}
    observations = (await client.get(f"/api/v1/projects/{pid}/observations")).json()["observations"]
    assert len(observations) == 3
    assert observations[0]["pack_price_paise"] == 19000
    assert observations[0]["offer_url"] == offer.offer_url
    assert observations[0]["field_evidence"][0]["source_url"] == offer.evidence[0].source_url


async def test_unknown_incompatible_and_stale_observations_do_not_trigger_alerts(setup):
    client, store, pid, reqs, offers, matches, _ = setup
    endpoint = f"/api/v1/projects/{pid}/watches"
    await client.post(endpoint, json={"requirement_id": reqs[0].id, "unit_price_below_paise": 10000,
        "notify_in_stock": True, "consent": True})
    offer = live_offer(reqs, offers, matches)
    offer.unit_pack_price_paise = None
    await record_research_observations(store, pid, {reqs[0].id: [offer]})
    offer.unit_pack_price_paise = 100
    offer.retrieved_at -= timedelta(days=1)
    await record_research_observations(store, pid, {reqs[0].id: [offer]})
    matches[offer.id].match_status = MatchStatus.INCOMPATIBLE
    await store.save_research_results(pid, offers, matches, None)
    offer.retrieved_at = datetime.now(timezone.utc)
    offer.stock_status = StockStatus.IN_STOCK
    await record_research_observations(store, pid, {reqs[0].id: [offer]})
    assert (await client.get(endpoint)).json()["notifications"] == []
    assert len((await client.get(f"/api/v1/projects/{pid}/observations")).json()["observations"]) == 3


async def test_history_and_watches_are_project_scoped(setup):
    client, store, pid, reqs, offers, matches, application = setup
    created = await client.post(f"/api/v1/projects/{pid}/watches", json={"requirement_id": reqs[0].id,
        "notify_in_stock": True, "consent": True})
    wid = created.json()["id"]
    other = ProjectStore(store.session, workspace_id="unrelated-buyer")
    async def other_store():
        yield other
    application.dependency_overrides[get_store] = other_store
    for path in [f"/api/v1/projects/{pid}/watches", f"/api/v1/projects/{pid}/observations"]:
        assert (await client.get(path)).status_code == 404
    assert (await client.patch(f"/api/v1/projects/{pid}/watches/{wid}", json={"enabled": False})).status_code == 404


async def test_remote_observation_and_notifications_use_one_invoker_transaction():
    store = SimpleNamespace(_request=AsyncMock(return_value=True), workspace_id="buyer")
    observation = {"id": str(uuid.uuid4()), "created_at": datetime.now(timezone.utc)}
    notification = {"id": str(uuid.uuid4()), "created_at": datetime.now(timezone.utc)}
    assert await MonitoringStore(store)._record_bundle(observation, [notification]) is True
    args = store._request.call_args
    assert args.args == ("POST", "rpc/sourcepilot_record_source_observation")
    assert isinstance(args.kwargs["body"]["p_observation"]["created_at"], str)
    assert args.kwargs["body"]["p_notifications"][0]["id"] == notification["id"]


async def test_failed_alert_insert_rolls_back_new_observation(setup, monkeypatch):
    client, store, pid, reqs, offers, matches, _ = setup
    await client.post(f"/api/v1/projects/{pid}/watches", json={"requirement_id": reqs[0].id,
        "unit_price_below_paise": 10000, "consent": True})
    repository = MonitoringStore(store)
    original = repository._insert
    async def fail_alert(model, table, values, **kwargs):
        if table == "sourcepilot_source_notifications":
            raise RuntimeError("Synthetic database interruption")
        return await original(model, table, values, **kwargs)
    monkeypatch.setattr(repository, "_insert", fail_alert)
    with pytest.raises(RuntimeError, match="database interruption"):
        await repository.record(pid, {reqs[0].id: [live_offer(reqs, offers, matches)]})
    assert await MonitoringStore(store).observations(pid) == []


async def test_demo_evidence_cannot_be_disguised_as_live_history(setup):
    _, store, pid, reqs, offers, matches, _ = setup
    offer = next(candidate for candidate in offers[reqs[0].id] if candidate.evidence).model_copy(deep=True)
    offer.is_demo_cached = False
    assert any(field.extraction_method == "demo_snapshot" for field in offer.evidence)
    assert await record_research_observations(store, pid, {reqs[0].id: [offer]}) == 0

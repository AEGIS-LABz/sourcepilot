"""Authentication boundaries and the JWT/RLS-backed persistence contract."""
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.v1 import routes
from app.config import get_settings
from app.db.supabase_store import SupabaseProjectStore
from app.fixtures.demo_data import build_demo_dataset
from app.main import app
from app.schemas import ActionDraftResponse, ActionDraftUpdate

A = "00000000-0000-4000-8000-0000000000a1"
B = "00000000-0000-4000-8000-0000000000b2"
PID = "00000000-0000-4000-8000-000000000001"
DID = "00000000-0000-4000-8000-000000000002"


@pytest.fixture()
def supabase_mode(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_mode", "supabase")
    monkeypatch.setattr(settings, "supabase_url", "https://sourcepilot.example.com")
    monkeypatch.setattr(settings, "supabase_publishable_key", "sb_publishable_test")
    return settings


def test_private_routes_require_auth_and_never_accept_user_headers(supabase_mode):
    with TestClient(app) as client:
        for path in ("/api/v1/projects", "/api/v1/activity", "/api/v1/auth/me", "/api/v1/suppliers/local?query=Jaipur"):
            response = client.get(path, headers={"X-User-ID": A})
            assert response.status_code == 401
        assert client.post("/api/v1/projects/load-demo").status_code == 401
        assert client.get("/api/v1/health").status_code == 200


def test_session_verified_with_auth_service_and_untrusted_metadata_ignored(supabase_mode, monkeypatch):
    original = httpx.AsyncClient
    def handle(request):
        assert request.url.path == "/auth/v1/user"
        assert request.headers["apikey"] == "sb_publishable_test"
        assert request.headers["authorization"] == "Bearer verified-token"
        return httpx.Response(200, json={"id": A, "email": "buyer@example.com", "role": "authenticated",
            "user_metadata": {"owner_id": B, "admin": True}})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    with TestClient(app) as client:
        response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer verified-token"})
        assert response.status_code == 200
        assert response.json()["id"] == A
        assert response.json()["storage_backend"] == "supabase"


@pytest.mark.parametrize("upstream,expected", [(401, 401), (403, 401), (500, 503)])
def test_expired_and_unavailable_auth_fails_closed(supabase_mode, monkeypatch, upstream, expected):
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(
        transport=httpx.MockTransport(lambda request: httpx.Response(upstream, json={"error": "unavailable"})), **kwargs))
    with TestClient(app) as client:
        assert client.get("/api/v1/projects", headers={"Authorization": "Bearer invalid"}).status_code == expected


def test_unconfigured_auth_and_production_guest_mode_fail_closed(supabase_mode, monkeypatch):
    monkeypatch.setattr(supabase_mode, "supabase_url", "")
    with TestClient(app) as client:
        assert client.get("/api/v1/projects").status_code == 503
        monkeypatch.setattr(supabase_mode, "auth_mode", "local")
        monkeypatch.setattr(supabase_mode, "app_env", "production")
        assert client.get("/api/v1/projects").status_code == 503


def test_research_stream_requires_the_run_owner(supabase_mode, monkeypatch):
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"id": B, "role": "authenticated"})), **kwargs))
    routes._RUN_QUEUES["owned-by-a"] = asyncio.Queue()
    routes._RUN_OWNERS["owned-by-a"] = A
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/research/owned-by-a/events", headers={"Authorization": "Bearer buyer-b"}).status_code == 404
    finally:
        routes._RUN_QUEUES.pop("owned-by-a", None)
        routes._RUN_OWNERS.pop("owned-by-a", None)


@pytest.mark.asyncio
async def test_supabase_store_uses_buyer_jwt_and_revokes_edited_approval(supabase_mode):
    reqs, constraints, offers, matches = build_demo_dataset()
    project = {"id": PID, "owner_id": A, "title": "QA", "source_type": "demo_snapshot", "status": "optimised",
        "requirements_json": [r.model_dump(mode="json") for r in reqs], "constraints_json": constraints.model_dump(mode="json"),
        "clarifications_json": [], "offers_json": {k: [o.model_dump(mode="json") for o in v] for k, v in offers.items()},
        "matches_json": {k: v.model_dump(mode="json") for k, v in matches.items()}, "quotation_json": None,
        "telemetry_json": None, "created_at": "2026-11-30T00:00:00Z", "updated_at": "2026-11-30T00:00:00Z"}
    draft = ActionDraftResponse(id=DID, draft_type="rfq", subject="RFQ", body_markdown="Old", user_approved=True).model_dump(mode="json")
    requests = []
    def handle(request):
        requests.append(request)
        assert request.headers["authorization"] == "Bearer buyer-token"
        assert request.headers["apikey"] == "sb_publishable_test"
        if request.url.path.endswith("sourcepilot_projects"):
            assert request.url.params["owner_id"] == f"eq.{A}"
            return httpx.Response(200, json=[project])
        if request.method == "PATCH":
            update = json.loads(request.content)
            assert update["user_approved"] is False
            return httpx.Response(200, json=[{**draft, **update}])
        return httpx.Response(200, json=[draft])
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        store = SupabaseProjectStore(client, A, "buyer-token")
        state = store.decode_project_state(await store.get_project(PID))
        assert len(state["requirements"]) == 10
        saved = await store.update_action_draft(PID, DID, ActionDraftUpdate(body_markdown="Edited"))
        assert saved.body_markdown == "Edited"
        assert not saved.user_approved
        assert await store.get_project("invalid-id") is None


@pytest.mark.asyncio
async def test_remote_requirement_update_is_atomic_and_rematches(supabase_mode):
    reqs, constraints, offers, matches = build_demo_dataset()
    row = SimpleNamespace(id=PID, requirements_json=json.dumps([r.model_dump(mode="json") for r in reqs]),
        constraints_json=constraints.model_dump_json(), clarifications_json="[]",
        offers_json=json.dumps({k:[o.model_dump(mode="json") for o in v] for k,v in offers.items()}),
        matches_json=json.dumps({k:m.model_dump(mode="json") for k,m in matches.items()}),
        quotation_json=None, telemetry_json=None, title="QA", source_type="demo", status="optimised")
    seen = []
    def handle(request):
        assert request.url.path.endswith("rpc/sourcepilot_update_requirements")
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=None)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        store = SupabaseProjectStore(client, A, "buyer-token")
        async def project(_): return row
        store.get_project = project
        req = next(r for r in reqs if r.hard_specs.get("pin_count") == 38)
        req.hard_specs["pin_count"] = 30
        await store.update_requirements(PID, reqs, constraints)
        original_38 = [o for o in offers[req.id] if o.extracted_specs.get("pin_count") == 38]
        assert all(seen[0]["p_matches"][o.id]["match_status"] == "incompatible" for o in original_38)


@pytest.mark.asyncio
async def test_database_failure_never_falls_back_to_guest_or_fake_data(supabase_mode):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(500, json={"error": "private details"}))) as client:
        store = SupabaseProjectStore(client, A, "buyer-token")
        with pytest.raises(HTTPException) as error:
            await store.list_projects()
        assert error.value.status_code == 503
        assert "private details" not in error.value.detail

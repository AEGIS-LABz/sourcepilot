"""Integration tests for Scrapingdog/Gemini settings endpoints and secret hygiene."""

import httpx
from fastapi.testclient import TestClient

from app.api.v1 import routes
from app.config import get_settings
from app.main import app


def test_settings_require_auth_in_supabase_mode(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_mode", "supabase")
    monkeypatch.setattr(settings, "supabase_url", "https://sourcepilot.example.com")
    monkeypatch.setattr(settings, "supabase_publishable_key", "sb_publishable_test")
    with TestClient(app) as client:
        assert client.get("/api/v1/settings/integrations").status_code == 401
        assert client.put("/api/v1/settings/integrations", json={"scrapingdog_api_key": "abc"}).status_code == 401


def test_settings_update_masks_keys_persists_env_and_tests_account(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("SUPABASE_URL=https://example.supabase.co\n", encoding="utf-8")
    monkeypatch.setattr(routes, "_LOCAL_ENV_PATH", env_file)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("AUTH_MODE", "local")
    get_settings.cache_clear()

    try:
        with TestClient(app) as client:
            res = client.put(
                "/api/v1/settings/integrations",
                json={
                    "scrapingdog_api_key": "sd_secret_test_key_9876",
                    "gemini_api_key": "gem_secret_key_4321",
                    "scrapingdog_run_credit_budget": 150,
                    "scrapingdog_daily_credit_budget": 600,
                },
            )
            assert res.status_code == 200
            body = res.json()
            assert body["scrapingdog_configured"] is True
            assert body["scrapingdog_key_hint"] == "••••9876"
            assert "sd_secret_test_key_9876" not in res.text
            assert body["llm_configured"] is True
            assert body["llm_key_hint"] == "••••4321"
            assert "gem_secret_key_4321" not in res.text
            assert body["scrapingdog_run_credit_budget"] == 150
            assert body["scrapingdog_daily_credit_budget"] == 600

            saved_text = env_file.read_text(encoding="utf-8")
            assert "SUPABASE_URL=https://example.supabase.co" in saved_text
            assert "SCRAPINGDOG_API_KEY=sd_secret_test_key_9876" in saved_text
            assert "GEMINI_API_KEY=gem_secret_key_4321" in saved_text

            # Reject newline control characters
            bad = client.put("/api/v1/settings/integrations", json={"scrapingdog_api_key": "bad\nKEY=evil"})
            assert bad.status_code == 422

            # Test Scrapingdog /account verification (0 credits) using live Scrapingdog field names
            original_async_client = httpx.AsyncClient
            monkeypatch.setattr(
                httpx,
                "AsyncClient",
                lambda **kwargs: original_async_client(
                    transport=httpx.MockTransport(
                        lambda req: httpx.Response(
                            200,
                            json={
                                "requestLimit": 50000,
                                "requestUsed": 250,
                                "remainingApiCredits": 49750,
                                "concurrency_limit": 5,
                                "pack": "free",
                            },
                        )
                    ),
                    **kwargs,
                ),
            )
            test_res = client.post("/api/v1/settings/integrations/test")
            assert test_res.status_code == 200
            assert test_res.json()["ok"] is True
            assert test_res.json()["account"]["credits_remaining"] == 49750
            assert test_res.json()["account"]["concurrency_limit"] == 5
            assert test_res.json()["account"]["request_limit"] == 50000

            # Test Gemini connection endpoint (mocked SDK probe)
            monkeypatch.setattr(
                routes,
                "_probe_gemini_sync",
                lambda key, model: {
                    "ok": True,
                    "model_available": True,
                    "model": model,
                    "suggested_models": [],
                    "note": f"Connected! Gemini API key & model '{model}' are ready.",
                },
            )
            gem_res = client.post("/api/v1/settings/integrations/test-gemini")
            assert gem_res.status_code == 200
            assert gem_res.json()["ok"] is True

            # Update Gemini model & test missing key returns 400
            model_res = client.put("/api/v1/settings/integrations", json={"gemini_model": "gemini-2.5-flash"})
            assert model_res.status_code == 200
            assert model_res.json()["llm_model"] == "gemini-2.5-flash"

            # Clear keys and verify production mode rejects runtime edits
            cleared = client.put(
                "/api/v1/settings/integrations",
                json={"clear_scrapingdog_key": True, "clear_gemini_key": True},
            )
            assert cleared.status_code == 200
            assert cleared.json()["scrapingdog_configured"] is False
            assert cleared.json()["llm_configured"] is False

            # Verify production mode rejects runtime edits even for an authenticated Supabase buyer
            settings = get_settings()
            monkeypatch.setattr(settings, "app_env", "production")
            monkeypatch.setattr(settings, "auth_mode", "supabase")
            monkeypatch.setattr(settings, "supabase_url", "https://sourcepilot.example.com")
            monkeypatch.setattr(settings, "supabase_publishable_key", "sb_publishable_test")
            monkeypatch.setattr(
                httpx,
                "AsyncClient",
                lambda **kwargs: original_async_client(
                    transport=httpx.MockTransport(
                        lambda req: httpx.Response(
                            200,
                            json={
                                "id": "00000000-0000-4000-8000-0000000000a1",
                                "email": "buyer@example.com",
                                "role": "authenticated",
                            },
                        )
                    ),
                    **kwargs,
                ),
            )
            blocked = client.put(
                "/api/v1/settings/integrations",
                headers={"Authorization": "Bearer verified-token"},
                json={"scrapingdog_api_key": "blocked"},
            )
            assert blocked.status_code == 403
    finally:
        monkeypatch.delenv("SCRAPINGDOG_API_KEY", raising=False)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("GEMINI_MODEL", raising=False)
        monkeypatch.delenv("SCRAPINGDOG_RUN_CREDIT_BUDGET", raising=False)
        monkeypatch.delenv("SCRAPINGDOG_DAILY_CREDIT_BUDGET", raising=False)
        get_settings.cache_clear()

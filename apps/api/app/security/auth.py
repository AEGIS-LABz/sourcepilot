"""Supabase-confirmed identity. Never authorise from client-supplied user metadata."""
from dataclasses import dataclass
from uuid import UUID

import httpx
from fastapi import HTTPException, Request

from app.config import get_settings


@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    email: str | None
    access_token: str
    email_verified: bool = False


PUBLIC_PATHS = {"/api/v1/health", "/api/v1/benchmarks/demo"}


async def get_current_user(request: Request) -> AuthenticatedUser | None:
    if request.url.path.rstrip("/") in PUBLIC_PATHS:
        return None
    settings = get_settings()
    if settings.auth_mode == "local":
        if settings.app_env not in {"development", "test"}:
            raise HTTPException(503, "Local guest access is disabled outside development and tests")
        return AuthenticatedUser("default", None, "")
    if not settings.supabase_url or not settings.supabase_publishable_key:
        raise HTTPException(503, "Supabase authentication is not configured")
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "Sign in to access your procurement workspace", headers={"WWW-Authenticate": "Bearer"})
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                f"{settings.supabase_url.rstrip('/')}/auth/v1/user",
                headers={"apikey": settings.supabase_publishable_key, "Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Unable to verify your session. Try again.") from exc
    if response.status_code in {401, 403}:
        raise HTTPException(401, "Your session expired. Sign in again.")
    if response.status_code != 200:
        raise HTTPException(503, "Authentication service is unavailable")
    try:
        user = response.json()
        user_id = str(UUID(user["id"]))
        if user.get("is_anonymous") or user.get("role") != "authenticated":
            raise ValueError("A registered account is required")
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(401, "Invalid authenticated user") from exc
    return AuthenticatedUser(user_id, user.get("email"), token, email_verified=bool(user.get("email_confirmed_at")))

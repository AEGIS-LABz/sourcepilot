"""Open an owner-scoped repository for a request or background research job."""
from contextlib import asynccontextmanager

import httpx

from app.config import get_settings
from app.db.store import ProjectStore, get_session_factory
from app.db.supabase_store import SupabaseProjectStore
from app.security.auth import AuthenticatedUser


@asynccontextmanager
async def open_store(user: AuthenticatedUser):
    if get_settings().auth_mode == "supabase":
        async with httpx.AsyncClient(timeout=30) as client:
            yield SupabaseProjectStore(client, user.id, user.access_token)
    else:
        async with get_session_factory()() as session:
            yield ProjectStore(session, workspace_id=user.id)

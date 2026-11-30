"""Route-wide role checks; database RLS independently enforces the same permissions."""
from fastapi import Depends, Request

from app.db.factory import open_store
from app.security.auth import get_current_user


async def enforce_project_permission(request: Request, user=Depends(get_current_user)):
    project_id = request.path_params.get("project_id")
    if project_id is None or user is None:
        return
    permission = "read" if request.method in {"GET", "HEAD"} else "write"
    if request.method == "PATCH" and "/actions/" in request.url.path:
        permission = "draft"  # The store/SQL validate actual edits versus approval-only changes.
    async with open_store(user) as store:
        await store.require_project_permission(project_id, permission)

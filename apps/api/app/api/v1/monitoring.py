"""Opt-in saved-evidence watches. No scheduled or paid provider requests."""
from typing import Literal, Optional
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.api.v1.routes import get_store
from app.db.monitoring import MonitoringStore
from app.db.store import ProjectStore
from app.security.auth import get_current_user

router = APIRouter(prefix="/api/v1", dependencies=[Depends(get_current_user)])


class WatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    requirement_id: str = Field(min_length=1, max_length=64)
    supplier_domain: Optional[str] = Field(default=None, min_length=1, max_length=255, pattern=r"^[a-zA-Z0-9.-]+$")
    unit_price_below_paise: Optional[int] = Field(default=None, ge=0, le=10**12)
    notify_in_stock: bool = False
    credit_cap: Literal[0] = 0
    consent: bool = Field(strict=True)

    @field_validator("supplier_domain")
    @classmethod
    def lowercase_domain(cls, value):
        return value.lower() if value else value

    @model_validator(mode="after")
    def criterion(self):
        if not self.consent:
            raise ValueError("Explicit consent is required for a watch")
        if self.unit_price_below_paise is None and not self.notify_in_stock:
            raise ValueError("Choose a price threshold or stock notification")
        if self.supplier_domain:
            self.supplier_domain = self.supplier_domain.lower()
        return self


class WatchUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool


@router.get("/projects/{project_id}/observations")
async def source_observations(project_id: str, store: ProjectStore = Depends(get_store)):
    observations = await MonitoringStore(store).observations(project_id)
    return {"observations": observations, "limit": 200, "as_of": datetime.now(timezone.utc).isoformat(), "note": "Latest saved real-source observations; demo snapshots are excluded. No provider refresh is performed."}


@router.get("/projects/{project_id}/watches")
async def source_watches(project_id: str, store: ProjectStore = Depends(get_store)):
    return await MonitoringStore(store).watches(project_id)


@router.post("/projects/{project_id}/watches", status_code=201)
async def create_source_watch(project_id: str, body: WatchBody, store: ProjectStore = Depends(get_store)):
    return await MonitoringStore(store).add_watch(project_id, body.model_dump(exclude={"consent"}))


@router.patch("/projects/{project_id}/watches/{watch_id}")
async def update_source_watch(project_id: str, watch_id: str, body: WatchUpdate, store: ProjectStore = Depends(get_store)):
    return await MonitoringStore(store).set_enabled(project_id, watch_id, body.enabled)


@router.delete("/projects/{project_id}/watches/{watch_id}")
async def remove_source_watch(project_id: str, watch_id: str, store: ProjectStore = Depends(get_store)):
    return await MonitoringStore(store).remove_watch(project_id, watch_id)

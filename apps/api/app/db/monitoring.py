"""Immutable source observations and opt-in alerts from saved research only.

This module never calls a supplier, sends a message, or starts paid research.
Prices remain source-listed pack prices; threshold comparisons use integer
cross-multiplication so fractional unit prices are never rounded into an alert.
"""
import json
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, delete, select
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SourceObservationRow(Base):
    __tablename__ = "source_observations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("procurement_projects.id"), index=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    recorded_by: Mapped[str] = mapped_column(String(64))
    requirement_id: Mapped[str] = mapped_column(String(64), index=True)
    supplier_domain: Mapped[str] = mapped_column(String(255))
    offer_url: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column(Text)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SourceWatchRow(Base):
    __tablename__ = "source_watches"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("procurement_projects.id"), index=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    buyer_id: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SourceNotificationRow(Base):
    __tablename__ = "source_notifications"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("procurement_projects.id"), index=True)
    owner_id: Mapped[str] = mapped_column(String(64))
    buyer_id: Mapped[str] = mapped_column(String(64), index=True)
    watch_id: Mapped[str] = mapped_column(String(64), ForeignKey("source_watches.id"))
    observation_id: Mapped[str] = mapped_column(String(64), ForeignKey("source_observations.id"))
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def _utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class MonitoringStore:
    def __init__(self, store):
        self.store = store
        self.remote = hasattr(store, "_request")

    async def _project(self, project_id, permission="read"):
        await self.store.require_project_permission(project_id, permission)
        row = await self.store.get_project(project_id)
        if row is None:
            raise HTTPException(404, "Project not found")
        return row

    async def _rows(self, model, table, project_id, *, personal=False, limit=200):
        if self.remote:
            params = {"project_id": f"eq.{project_id}", "order": "created_at.desc", "limit": str(limit)}
            if personal:
                params["buyer_id"] = f"eq.{self.store.workspace_id}"
            return await self.store._request("GET", table, params=params)
        statement = select(model).where(model.project_id == project_id)
        if personal:
            statement = statement.where(model.buyer_id == self.store.workspace_id)
        rows = (await self.store.session.execute(statement.order_by(model.created_at.desc()).limit(limit))).scalars().all()
        result = []
        for row in rows:
            values = {column.name: getattr(row, column.name) for column in model.__table__.columns}
            values["payload_json"] = json.loads(values["payload_json"])
            result.append(values)
        return result

    async def _insert(self, model, table, values, *, idempotent=False, commit=True):
        if self.remote:
            if idempotent:
                previous = await self.store._request("GET", table, params={"id": f"eq.{values['id']}", "limit": "1"})
                if previous:
                    return False
            payload = {key: value.isoformat() if isinstance(value, datetime) else value for key, value in values.items()}
            await self.store._request("POST", table, body=payload)
        else:
            if idempotent and await self.store.session.get(model, values["id"]):
                return False
            payload = dict(values)
            payload["payload_json"] = json.dumps(payload["payload_json"])
            self.store.session.add(model(**payload))
            if commit:
                await self.store.session.commit()
        return True

    async def _record_bundle(self, observation, notifications):
        if self.remote:
            observation = {key: value.isoformat() if isinstance(value, datetime) else value for key, value in observation.items()}
            notifications = [{key: value.isoformat() if isinstance(value, datetime) else value for key, value in row.items()} for row in notifications]
            return await self.store._request("POST", "rpc/sourcepilot_record_source_observation",
                body={"p_observation": observation, "p_notifications": notifications})
        try:
            inserted = await self._insert(SourceObservationRow, "sourcepilot_source_observations", observation, idempotent=True, commit=False)
            for notification in notifications:
                await self._insert(SourceNotificationRow, "sourcepilot_source_notifications", notification, idempotent=True, commit=False)
            await self.store.session.commit()
            return inserted
        except Exception:
            await self.store.session.rollback()
            raise

    async def observations(self, project_id):
        await self._project(project_id)
        rows = await self._rows(SourceObservationRow, "sourcepilot_source_observations", project_id)
        rows.sort(key=lambda row: _utc(row["observed_at"]), reverse=True)
        return [{**row["payload_json"], "id": row["id"], "observed_at": _utc(row["observed_at"]).isoformat()} for row in rows]

    async def watches(self, project_id):
        await self._project(project_id)
        watches = await self._rows(SourceWatchRow, "sourcepilot_source_watches", project_id, personal=True, limit=50)
        notifications = await self._rows(SourceNotificationRow, "sourcepilot_source_notifications", project_id, personal=True, limit=100)
        return {"watches": [{**row["payload_json"], "id": row["id"], "enabled": row["enabled"]} for row in watches],
                "notifications": [{**row["payload_json"], "id": row["id"], "watch_id": row["watch_id"],
                    "created_at": _utc(row["created_at"]).isoformat()} for row in notifications],
                "monitoring_credits": 0, "refresh_mode": "saved_research_only"}

    async def add_watch(self, project_id, payload):
        project = await self._project(project_id)
        state = self.store.decode_project_state(project)
        if payload["requirement_id"] not in {row.id for row in state["requirements"]}:
            raise HTTPException(422, "Choose an existing requirement")
        existing = await self._rows(SourceWatchRow, "sourcepilot_source_watches", project_id, personal=True, limit=50)
        if len(existing) >= 50:
            raise HTTPException(409, "Up to 50 watches per project; remove an existing watch first")
        values = {"id": str(uuid.uuid4()), "project_id": project_id, "owner_id": project.workspace_id,
                  "buyer_id": self.store.workspace_id, "payload_json": payload, "enabled": True,
                  "created_at": datetime.now(timezone.utc)}
        await self._insert(SourceWatchRow, "sourcepilot_source_watches", values)
        return {**payload, "id": values["id"], "enabled": True}

    async def set_enabled(self, project_id, watch_id, enabled):
        await self._project(project_id)
        if self.remote:
            rows = await self.store._request("PATCH", "sourcepilot_source_watches", params={
                "id": f"eq.{watch_id}", "project_id": f"eq.{project_id}", "buyer_id": f"eq.{self.store.workspace_id}"}, body={"enabled": enabled})
            if not rows:
                raise HTTPException(404, "Watch not found")
        else:
            row = (await self.store.session.execute(select(SourceWatchRow).where(SourceWatchRow.id == watch_id,
                SourceWatchRow.project_id == project_id, SourceWatchRow.buyer_id == self.store.workspace_id))).scalar_one_or_none()
            if row is None:
                raise HTTPException(404, "Watch not found")
            row.enabled = enabled
            await self.store.session.commit()
        return {"id": watch_id, "enabled": enabled}

    async def record(self, project_id, offers_by_req):
        project = await self._project(project_id, "write")
        state = self.store.decode_project_state(project)
        # All project watches are evaluated, but notifications remain private to their buyer.
        watches = await self._rows(SourceWatchRow, "sourcepilot_source_watches", project_id, limit=1000)
        now = datetime.now(timezone.utc)
        recorded = 0
        for requirement_id, offers in offers_by_req.items():
            for offer in offers:
                if offer.is_demo_cached or any(field.extraction_method == "demo_snapshot" for field in offer.evidence):
                    continue
                observed = _utc(offer.retrieved_at)
                payload = {"requirement_id": requirement_id, "offer_id": offer.id, "supplier_domain": offer.supplier_domain,
                    "offer_url": offer.offer_url, "title": offer.raw_title, "pack_price_paise": offer.unit_pack_price_paise,
                    "pack_size": offer.pack_size, "tax_inclusive": offer.tax_inclusive, "stock_status": offer.stock_status.value,
                    "field_evidence": [field.model_dump(mode="json") for field in offer.evidence], "is_demo_cached": False}
                identity = json.dumps([project_id, payload, observed.isoformat()], sort_keys=True)
                observation_id = str(uuid.uuid5(uuid.NAMESPACE_URL, identity))
                observation = {
                    "id": observation_id, "project_id": project_id, "owner_id": project.workspace_id,
                    "recorded_by": self.store.workspace_id, "payload_json": payload,
                    "requirement_id": requirement_id, "supplier_domain": offer.supplier_domain, "offer_url": offer.offer_url,
                    "observed_at": observed, "created_at": now}
                notifications = []
                match = state["matches_by_offer"].get(offer.id)
                compatible = match and (match.match_status.value in {"exact_match", "spec_equivalent"}
                    or match.match_status.value == "potential_alternative" and match.user_override_approved)
                if not compatible or not -timedelta(minutes=5) <= now - observed <= timedelta(hours=6):
                    recorded += bool(await self._record_bundle(observation, []))
                    continue
                applicable = [watch for watch in watches if watch["enabled"] and watch["payload_json"]["requirement_id"] == requirement_id
                    and (not watch["payload_json"].get("supplier_domain") or watch["payload_json"]["supplier_domain"] == offer.supplier_domain)]
                if not applicable:
                    recorded += bool(await self._record_bundle(observation, []))
                    continue
                if self.remote:
                    earlier = await self.store._request("GET", "sourcepilot_source_observations", params={
                        "project_id": f"eq.{project_id}", "requirement_id": f"eq.{requirement_id}",
                        "supplier_domain": f"eq.{offer.supplier_domain}", "offer_url": f"eq.{offer.offer_url}",
                        "observed_at": f"lt.{observed.isoformat()}", "order": "observed_at.desc", "limit": "1"})
                    prior = earlier[0]["payload_json"] if earlier else None
                else:
                    earlier = (await self.store.session.execute(select(SourceObservationRow).where(
                        SourceObservationRow.project_id == project_id, SourceObservationRow.requirement_id == requirement_id,
                        SourceObservationRow.supplier_domain == offer.supplier_domain, SourceObservationRow.offer_url == offer.offer_url,
                        SourceObservationRow.observed_at < observed).order_by(SourceObservationRow.observed_at.desc()).limit(1))).scalar_one_or_none()
                    prior = json.loads(earlier.payload_json) if earlier else None
                for watch in applicable:
                    rule = watch["payload_json"]
                    if not watch["enabled"] or rule["requirement_id"] != requirement_id or rule.get("supplier_domain") and rule["supplier_domain"] != offer.supplier_domain:
                        continue
                    threshold = rule.get("unit_price_below_paise")
                    below = threshold is not None and offer.unit_pack_price_paise is not None and offer.unit_pack_price_paise <= threshold * offer.pack_size
                    was_below = prior and prior["pack_price_paise"] is not None and threshold is not None and prior["pack_price_paise"] <= threshold * prior["pack_size"]
                    stock = rule.get("notify_in_stock") and offer.stock_status.value in {"in_stock", "low_stock"}
                    was_stock = prior and prior["stock_status"] in {"in_stock", "low_stock"}
                    events = (["listed_unit_price_at_or_below_threshold"] if below and not was_below else []) + (["observed_in_stock"] if stock and not was_stock else [])
                    if not events:
                        continue
                    notifications.append({
                        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, watch["id"] + observation_id)), "project_id": project_id,
                        "owner_id": project.workspace_id, "buyer_id": watch["buyer_id"], "watch_id": watch["id"],
                        "observation_id": observation_id, "created_at": now,
                        "payload_json": {"events": events, "observation": {**payload, "observed_at": observed.isoformat()},
                            "note": "Source observation, not a purchasing recommendation. Confirm stock, tax and shipping before ordering."}})
                recorded += bool(await self._record_bundle(observation, notifications))
        return recorded

    async def remove_watch(self, project_id, watch_id):
        await self._project(project_id)
        if self.remote:
            rows = await self.store._request("DELETE", "sourcepilot_source_watches", params={"id": f"eq.{watch_id}",
                "project_id": f"eq.{project_id}", "buyer_id": f"eq.{self.store.workspace_id}"})
            if not rows:
                raise HTTPException(404, "Watch not found")
        else:
            row = (await self.store.session.execute(select(SourceWatchRow).where(SourceWatchRow.id == watch_id,
                SourceWatchRow.project_id == project_id, SourceWatchRow.buyer_id == self.store.workspace_id))).scalar_one_or_none()
            if row is None:
                raise HTTPException(404, "Watch not found")
            await self.store.session.execute(delete(SourceNotificationRow).where(SourceNotificationRow.watch_id == watch_id))
            await self.store.session.delete(row)
            await self.store.session.commit()
        return {"id": watch_id, "removed": True}


async def record_research_observations(store, project_id, offers_by_req):
    return await MonitoringStore(store).record(project_id, offers_by_req)

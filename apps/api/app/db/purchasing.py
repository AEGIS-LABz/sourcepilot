"""Append-only buyer-owned purchasing handoff records; no ordering integration."""
import json
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from app.db.store import Base


class PurchasingRecordRow(Base):
    __tablename__ = "purchasing_records"
    __table_args__ = (UniqueConstraint("owner_id", "project_id", "kind", "reference_key"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("procurement_projects.id"), index=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    recorded_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(24))
    parent_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    supplier_domain: Mapped[str] = mapped_column(String(253))
    reference_key: Mapped[str] = mapped_column(String(400))
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def _public(row):
    return {"id": row.id, "project_id": row.project_id, "kind": row.kind,
        "parent_id": row.parent_id, "supplier_domain": row.supplier_domain,
        "payload": json.loads(row.payload_json), "recorded_by": row.recorded_by, "created_at": row.created_at.isoformat()}


async def list_records(store, project_id):
    project=await store.get_project(project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    if hasattr(store, "_request"):
        records=[]
        while True:
            batch=await store._request("GET", "sourcepilot_purchasing_records", params={
                "project_id": f"eq.{project_id}", "owner_id": f"eq.{project.workspace_id}",
                "order": "created_at.asc,id.asc", "limit": "1000", "offset":str(len(records))})
            records.extend(batch)
            if len(batch)<1000:return records
    rows = (await store.session.execute(select(PurchasingRecordRow).where(
        PurchasingRecordRow.project_id == project_id, PurchasingRecordRow.owner_id == project.workspace_id)
        .order_by(PurchasingRecordRow.created_at, PurchasingRecordRow.id))).scalars().all()
    return [_public(row) for row in rows]


def received_quantities(records, order_id):
    counts = {}
    for record in records:
        if record["kind"] == "receipt" and record["parent_id"] == order_id:
            for offer_id, quantity in record["payload"]["quantities"].items():
                counts[offer_id] = counts.get(offer_id, 0) + quantity
    return counts


def validate_receipt(order, payload, previous):
    ordered = {line["offer_id"]: line["units_received"] for line in order["payload"]["lines"]}
    if set(payload["quantities"]) - set(ordered):
        raise HTTPException(422, "Receipt contains an item outside this supplier order")
    excess = {key: previous.get(key, 0) + quantity - ordered[key]
        for key, quantity in payload["quantities"].items()
        if previous.get(key, 0) + quantity > ordered[key]}
    if excess and len((payload.get("exception_reason") or "").strip()) < 10:
        raise HTTPException(409, "Received quantity exceeds the order. Record an explicit exception reason.")


async def append_record(store, project_id, kind, supplier_domain, payload, reference_key, parent_id=None):
    await store.require_project_permission(project_id, "write")
    project = await store.get_project(project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    if hasattr(store, "_request"):
        # Database trigger repeats revision/approval and cumulative receipt checks
        # under a project row lock; the buyer JWT remains subject to RLS.
        result = await store._request("POST", "sourcepilot_purchasing_records", body={
            "id": str(uuid.uuid4()), "project_id": project_id, "owner_id": project.workspace_id,"recorded_by":store.workspace_id,
            "kind": kind, "parent_id": parent_id, "supplier_domain": supplier_domain,
            "reference_key": reference_key, "payload": payload})
        return result[0]
    # UPDATE/CAS lock makes concurrent receipt sums and approval snapshots atomic
    # in SQLite as well as PostgreSQL-backed local stores.
    await store._guard_project_revision(project_id, project.input_revision)
    records = await list_records(store, project_id)
    if kind == "purchase_order":
        if payload["input_revision"] != project.input_revision:
            raise HTTPException(409, "Requirements changed. Review and approve the current plan first.")
        current = await store.get_latest_optimisation(project_id)
        plan = next((p for p in current.plans if p.id == payload["plan_id"]), None) if current else None
        drafts = await store.list_action_drafts(project_id)
        draft = next((d for d in drafts if d.id == payload["draft_id"]), None)
        if (not plan or not draft or not draft.user_approved or draft.plan_id != plan.id
                or draft.input_revision != project.input_revision
                or draft.revision != payload["draft_snapshot"]["revision"]):
            raise HTTPException(409, "The approved draft or plan changed. Reload before creating the handoff.")
        if plan.model_dump(mode="json") != payload["plan_snapshot"]:
            raise HTTPException(409, "The selected plan snapshot changed")
    if parent_id:
        order = next((r for r in records if r["id"] == parent_id and r["kind"] == "purchase_order"), None)
        if not order:
            raise HTTPException(404, "Purchase order not found")
        if order["supplier_domain"] != supplier_domain:
            raise HTTPException(422, "Supplier does not match the purchase order")
        received = received_quantities(records, parent_id)
        if kind == "receipt":
            validate_receipt(order, payload, received)
        if kind == "invoice":
            billed={}
            sizes={line["offer_id"]:line["pack_size"] for line in order["payload"]["lines"]}
            for old in records:
                if old["kind"]=="invoice" and old["parent_id"]==parent_id:
                    for line in old["payload"]["lines"]:
                        billed[line["offer_id"]]=billed.get(line["offer_id"],0)+line["packs"]*sizes[line["offer_id"]]
            payload = {**payload, "received_quantities_at_record": received,"billed_quantities_before_record":billed}
    row = PurchasingRecordRow(id=str(uuid.uuid4()), project_id=project_id, owner_id=project.workspace_id,recorded_by=store.workspace_id,
        kind=kind, parent_id=parent_id, supplier_domain=supplier_domain,
        reference_key=reference_key, payload_json=json.dumps(payload), created_at=datetime.now(timezone.utc))
    store.session.add(row)
    try:
        await store.session.commit()
    except IntegrityError as exc:
        await store.session.rollback()
        raise HTTPException(409, "This handoff, receipt reference or invoice number is already recorded") from exc
    return _public(row)

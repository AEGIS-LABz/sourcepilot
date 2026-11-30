"""Purchasing handoff is owner-scoped, immutable and deterministic."""
import asyncio
import tempfile
import uuid
from datetime import datetime,timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker,create_async_engine

from app.api.v1.purchasing import reconcile_invoice,router
from app.api.v1.routes import get_store
from app.db.store import Base,ProjectStore
from app.db.collaboration_models import ProjectMembershipRow
from app.matching.equivalence import evaluate_product_match
from app.optimiser.solver import optimise_procurement
from app.schemas import ActionDraftResponse,ActionDraftUpdate,FieldEvidence,NormalizedOffer,ProjectConstraints,RequirementSpec,StockStatus


@pytest.fixture
async def purchasing_api():
    directory = Path(tempfile.mkdtemp(prefix="sourcepilot-po-"))
    database=directory/"purchasing.db"
    engine=create_async_engine(f"sqlite+aiosqlite:///{database.as_posix()}")
    async with engine.begin() as connection:await connection.run_sync(Base.metadata.create_all)
    factory=async_sessionmaker(engine,expire_on_commit=False)
    project_id=str(uuid.uuid4())
    now=datetime.now(timezone.utc)
    req=RequirementSpec(id="sensor",item_name="HC-SR04 Sensor",quantity=2)
    offer=NormalizedOffer(id="offer",requirement_id=req.id,supplier_domain="supplier.example",supplier_name="Supplier",
        offer_url="https://supplier.example/sensor",raw_title=req.item_name,unit_pack_price_paise=11800,
        tax_inclusive=True,gst_rate_bps=1800,base_shipping_paise=0,gst_invoice_supported=True,
        stock_status=StockStatus.IN_STOCK,available_stock_packs=50,retrieved_at=now,
        evidence=[FieldEvidence(field_name=name,extracted_value="Source observation",source_url="https://supplier.example/sensor",
            source_domain="supplier.example",extraction_method="json_ld",verification_status="confirmed",retrieved_at=now)
            for name in ["price","stock","shipping","gst","specifications"]])
    constraints=ProjectConstraints()
    matches={offer.id:evaluate_product_match(req,offer)}
    async with factory() as session:
        store=ProjectStore(session)
        await store.create_project(project_id,"Handoff","test",[req],constraints,[])
        await store.save_research_results(project_id,{req.id:[offer]},matches,None)
        opt=optimise_procurement(project_id,[req],{req.id:[offer]},matches,constraints)
        await store.save_optimisation(opt)
        plan=opt.plans[0]
        draft=ActionDraftResponse(id=str(uuid.uuid4()),draft_type="po_draft",subject="Order review",body_markdown="Two sensors approved",
            plan_id=plan.id,input_revision=(await store.get_project(project_id)).input_revision)
        await store.save_action_draft(project_id,draft)
        await store.update_action_draft(project_id,draft.id,ActionDraftUpdate(user_approved=True))
    app=FastAPI()
    app.include_router(router)
    owner={"id":"default"}
    async def dependency():
        async with factory() as session:yield ProjectStore(session,owner["id"])
    app.dependency_overrides[get_store]=dependency
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
        yield client,project_id,plan.id,draft.id,owner,factory
    await engine.dispose()
    database.unlink(missing_ok=True)
    directory.rmdir()


async def create_order(client,project_id,plan_id,draft_id):
    response=await client.post(f"/api/v1/projects/{project_id}/purchase-orders",json={
        "plan_id":plan_id,"draft_id":draft_id,"supplier_domain":"supplier.example"})
    assert response.status_code==201,response.text
    return response.json()


@pytest.mark.asyncio
async def test_order_pins_approval_and_receipt_cap_is_cumulative(purchasing_api):
    client,pid,plan,draft,_,_=purchasing_api
    order=await create_order(client,pid,plan,draft)
    assert order["payload"]["draft_snapshot"]["user_approved"]
    assert order["payload"]["draft_snapshot"]["plan_id"]==plan
    path=f"/api/v1/projects/{pid}/purchase-orders/{order['id']}/receipts"
    assert (await client.post(path,json={"reference":"GRN1","quantities":{"offer":1}})).status_code==201
    excess=await client.post(path,json={"reference":"GRN2","quantities":{"offer":2}})
    assert excess.status_code==409
    assert (await client.post(path,json={"reference":"GRN2","quantities":{"offer":2},
        "exception_reason":"Supplier included an approved spare unit"})).status_code==201
    history=(await client.get(f"/api/v1/projects/{pid}/purchasing")).json()
    assert history["orders"][0]["received_quantities"]=={"offer":3}
    assert (await client.post(path,json={"reference":"GRN1","quantities":{"offer":1}})).status_code==409


@pytest.mark.asyncio
async def test_invoice_gst_math_missing_fields_and_cumulative_overbilling(purchasing_api):
    client,pid,plan,draft,_,_=purchasing_api
    order=await create_order(client,pid,plan,draft)
    root=f"/api/v1/projects/{pid}/purchase-orders/{order['id']}"
    await client.post(root+"/receipts",json={"reference":"GRN","quantities":{"offer":2}})
    invoice={"invoice_number":"INV1","lines":[{"offer_id":"offer","packs":2,"unit_pack_price_paise":10000,
        "tax_inclusive":False,"gst_rate_bps":1800}],"shipping_paise":0}
    response=await client.post(root+"/invoices",json=invoice)
    assert response.status_code==201,response.text
    summary=response.json()["reconciliation"]
    assert summary["cash_total_paise"]==23600
    assert summary["items_delta_paise"]==0 and summary["status"]=="matched"
    again=await client.post(root+"/invoices",json={**invoice,"invoice_number":"INV2"})
    assert any("cumulative billed" in issue for issue in again.json()["reconciliation"]["issues"])
    missing=await client.post(root+"/invoices",json={"invoice_number":"INV3","lines":[{"offer_id":"offer","packs":1}]})
    assert missing.json()["reconciliation"]["cash_total_paise"] is None
    assert missing.json()["reconciliation"]["items_delta_paise"] is None
    assert missing.json()["reconciliation"]["status"]=="needs_review"


@pytest.mark.asyncio
async def test_handoff_rejects_stale_or_unapproved_draft_and_other_buyer(purchasing_api):
    client,pid,plan,draft,owner,factory=purchasing_api
    owner["id"]="another-buyer"
    assert (await client.get(f"/api/v1/projects/{pid}/purchasing")).status_code==404
    assert (await client.post(f"/api/v1/projects/{pid}/purchase-orders",json={"plan_id":plan,"draft_id":draft,
        "supplier_domain":"supplier.example"})).status_code==404
    owner["id"]="default"
    async with factory() as session:
        await ProjectStore(session).update_action_draft(pid,draft,ActionDraftUpdate(user_approved=False))
    response=await client.post(f"/api/v1/projects/{pid}/purchase-orders",json={"plan_id":plan,"draft_id":draft,
        "supplier_domain":"supplier.example"})
    assert response.status_code==409


@pytest.mark.asyncio
async def test_supplier_history_uses_only_recorded_samples(purchasing_api):
    client,pid,_,_,_,_=purchasing_api
    path=f"/api/v1/projects/{pid}/supplier-observations"
    for index,days,rating in [(1,3,5),(2,7,3)]:
        response=await client.post(path,json={"supplier_domain":"supplier.example","reference":f"GRN{index}",
            "source_url":"https://supplier.example/delivery","delivery_days":days,"quality_rating":rating,
            "notes":"Measured from dispatch to receipt"})
        assert response.status_code==201,response.text
    summary=(await client.get(f"/api/v1/projects/{pid}/purchasing")).json()["suppliers"][0]
    assert summary["observation_count"]==2
    assert summary["average_delivery_days"]=="5.00"
    assert summary["average_quality_rating"]=="4.00"
    assert (await client.post(path,json={"supplier_domain":"supplier.example","reference":"bad",
        "notes":"No measurement provided"})).status_code==422


@pytest.mark.asyncio
async def test_concurrent_receipts_cannot_both_consume_the_same_remaining_quantity(purchasing_api):
    client,pid,plan,draft,_,_=purchasing_api
    order=await create_order(client,pid,plan,draft)
    path=f"/api/v1/projects/{pid}/purchase-orders/{order['id']}/receipts"
    responses=await asyncio.gather(*[client.post(path,json={"reference":f"delivery-{i}","quantities":{"offer":2}}) for i in range(2)])
    assert sorted(response.status_code for response in responses)==[201,409]
    orders=(await client.get(f"/api/v1/projects/{pid}/purchasing")).json()["orders"]
    assert orders[0]["received_quantities"]=={"offer":2}


@pytest.mark.asyncio
async def test_receipt_quantity_types_and_unordered_invoice_lines_are_rejected(purchasing_api):
    client,pid,plan,draft,_,_=purchasing_api
    order=await create_order(client,pid,plan,draft)
    root=f"/api/v1/projects/{pid}/purchase-orders/{order['id']}"
    for quantity in [True,1.2,-1]:
        assert (await client.post(root+"/receipts",json={"reference":"bad","quantities":{"offer":quantity}})).status_code==422
    assert (await client.post(root+"/invoices",json={"invoice_number":"bad","lines":[{"offer_id":"outside","packs":1}]})).status_code==422


def test_net_itc_invoice_comparison_never_assumes_a_missing_tax_rate():
    order={"supplier_domain":"supplier.example","payload":{"constraints":{"claim_itc":True},
        "lines":[{"offer_id":"offer","item_name":"Sensor","pack_size":1,"units_received":2,"effective_pack_price_paise":10000}],
        "plan_snapshot":{"supplier_summaries":[{"supplier_domain":"supplier.example","shipping_paise":0,"shipping_unknown":False}]}}}
    invoice={"payload":{"lines":[{"offer_id":"offer","packs":2,"unit_pack_price_paise":11800,
        "tax_inclusive":True,"gst_rate_bps":1800}],"shipping_paise":0,"received_quantities_at_record":{"offer":2}}}
    assert reconcile_invoice(order,invoice)["status"]=="matched"
    invoice["payload"]["lines"][0]["gst_rate_bps"]=None
    result=reconcile_invoice(order,invoice)
    assert result["cash_total_paise"]==23600
    assert result["items_delta_paise"] is None
    assert result["status"]=="needs_review"


@pytest.mark.asyncio
async def test_shared_buyers_record_for_project_owner_and_reviewers_read_without_writes(purchasing_api):
    client,pid,plan,draft,actor,factory=purchasing_api
    order=await create_order(client,pid,plan,draft)
    async with factory() as session:
        for role in ["buyer","reviewer","approver"]:
            session.add(ProjectMembershipRow(id=str(uuid.uuid4()),project_id=pid,owner_id="default",
                user_id=role,role=role,created_at=datetime.now(timezone.utc)))
        await session.commit()
    actor["id"]="buyer"
    history=(await client.get(f"/api/v1/projects/{pid}/purchasing")).json()
    assert history["orders"][0]["id"]==order["id"]
    receipt=await client.post(f"/api/v1/projects/{pid}/purchase-orders/{order['id']}/receipts",
        json={"reference":"buyer-GRN","quantities":{"offer":1}})
    assert receipt.status_code==201,receipt.text
    assert receipt.json()["recorded_by"]=="buyer"
    for role in ["reviewer","approver"]:
        actor["id"]=role
        history=(await client.get(f"/api/v1/projects/{pid}/purchasing")).json()
        assert history["orders"][0]["received_quantities"]=={"offer":1}
        assert (await client.post(f"/api/v1/projects/{pid}/purchase-orders/{order['id']}/receipts",
            json={"reference":f"{role}-GRN","quantities":{"offer":1}})).status_code==403

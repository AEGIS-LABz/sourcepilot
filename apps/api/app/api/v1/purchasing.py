"""Manual PO handoff, receiving and deterministic invoice reconciliation."""
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.v1.routes import get_store
from app.db.purchasing import append_record, list_records, received_quantities
from app.normalisation.landed_cost import compute_tax_split_paise
from app.security.auth import get_current_user
from app.security.guards import SecurityValidationError, validate_public_url


router = APIRouter(prefix="/api/v1", dependencies=[Depends(get_current_user)])


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class PurchaseOrderBody(StrictBody):
    plan_id: str = Field(min_length=1,max_length=64)
    draft_id: str = Field(min_length=1,max_length=64)
    supplier_domain: str = Field(min_length=1,max_length=253,pattern=r"^[A-Za-z0-9.-]+$")
    exception_reason: Optional[str] = Field(default=None,max_length=2000)


class ReceiptBody(StrictBody):
    quantities: dict[str,int] = Field(min_length=1,max_length=200)
    reference: str = Field(min_length=1,max_length=100)
    exception_reason: Optional[str] = Field(default=None,max_length=2000)

    @model_validator(mode="after")
    def positive_quantities(self):
        if any(isinstance(q,bool) or not 1 <= q <= 1000000 for q in self.quantities.values()):
            raise ValueError("Received quantities must be positive whole units up to 1,000,000")
        return self


class InvoiceLine(StrictBody):
    offer_id: str = Field(min_length=1,max_length=100)
    packs: int = Field(strict=True,ge=1,le=1000000)
    unit_pack_price_paise: Optional[int] = Field(default=None,strict=True,ge=0,le=1000000000000)
    tax_inclusive: Optional[bool] = None
    gst_rate_bps: Optional[int] = Field(default=None,strict=True,ge=0,le=10000)


class InvoiceBody(StrictBody):
    invoice_number: str = Field(min_length=1,max_length=100)
    lines: list[InvoiceLine] = Field(min_length=1,max_length=200)
    shipping_paise: Optional[int] = Field(default=None,strict=True,ge=0,le=1000000000000)

    @model_validator(mode="after")
    def unique_lines(self):
        if len({line.offer_id for line in self.lines}) != len(self.lines):
            raise ValueError("Combine duplicate invoice offer IDs into one line")
        return self


class SupplierObservationBody(StrictBody):
    supplier_domain: str = Field(min_length=1,max_length=253,pattern=r"^[A-Za-z0-9.-]+$")
    reference: str = Field(min_length=1,max_length=100)
    source_url: Optional[str] = Field(default=None,max_length=2000)
    delivery_days: Optional[int] = Field(default=None,strict=True,ge=0,le=3650)
    quality_rating: Optional[int] = Field(default=None,strict=True,ge=1,le=5)
    notes: str = Field(min_length=5,max_length=3000)

    @model_validator(mode="after")
    def observed_measure(self):
        if self.delivery_days is None and self.quality_rating is None:
            raise ValueError("Record an observed delivery time or quality rating")
        return self


def reconcile_invoice(order, invoice):
    """Compute from recorded invoice inputs, never from supplied calculated totals."""
    payload = invoice["payload"]
    ordered = {line["offer_id"]:line for line in order["payload"]["lines"]}
    received = payload.get("received_quantities_at_record", {})
    previous_billed = payload.get("billed_quantities_before_record", {})
    claim_itc = order["payload"]["constraints"].get("claim_itc",False)
    lines, issues = [], []
    known_cash_subtotal = 0
    complete_cash = True
    comparison_delta = 0
    complete_comparison = True
    for item in payload["lines"]:
        line = ordered.get(item["offer_id"])
        if not line:
            issues.append(f"Unknown ordered item: {item['offer_id']}")
            complete_cash = complete_comparison = False
            continue
        units = item["packs"] * line["pack_size"]
        price, tax_inclusive, rate = item.get("unit_pack_price_paise"),item.get("tax_inclusive"),item.get("gst_rate_bps")
        cash = net = None
        if price is not None and tax_inclusive is not None and (tax_inclusive or rate is not None):
            cash,net = compute_tax_split_paise(price * item["packs"],tax_inclusive,rate)
        else:
            issues.append(f"{line['item_name']}: price or tax basis is unknown")
            complete_cash = False
        comparison = net if claim_itc else cash
        expected = line["effective_pack_price_paise"] * item["packs"]
        delta = comparison - expected if comparison is not None else None
        if delta is None:
            complete_comparison = False
            if claim_itc:
                issues.append(f"{line['item_name']}: GST rate is required for the net-of-ITC comparison")
        else:
            comparison_delta += delta
            if delta:
                issues.append(f"{line['item_name']}: billed amount differs from the approved plan basis")
        if cash is not None:
            known_cash_subtotal += cash
        cumulative = previous_billed.get(item["offer_id"],0)+units
        if cumulative > received.get(item["offer_id"],0):
            issues.append(f"{line['item_name']}: cumulative billed units exceed recorded receipts")
        if cumulative > line["units_received"]:
            issues.append(f"{line['item_name']}: cumulative billed units exceed ordered units")
        lines.append({"offer_id":item["offer_id"],"item_name":line["item_name"],"billed_units":units,
            "cumulative_billed_units":cumulative,"received_units_at_record":received.get(item["offer_id"],0),
            "ordered_units":line["units_received"],"cash_amount_paise":cash,
            "comparison_amount_paise":comparison,"expected_comparison_paise":expected,"delta_paise":delta})
    shipping = payload.get("shipping_paise")
    supplier = next(s for s in order["payload"]["plan_snapshot"]["supplier_summaries"] if s["supplier_domain"]==order["supplier_domain"])
    if shipping is None:
        issues.append("Invoice shipping is unknown")
    if supplier.get("shipping_unknown"):
        issues.append("Approved-plan shipping was unknown; supplier confirmation is required")
    shipping_delta = shipping-supplier["shipping_paise"] if shipping is not None and supplier.get("shipping_paise") is not None else None
    if shipping_delta:
        issues.append("Shipping differs from the approved supplier order")
    return {"status":"needs_review" if issues else "matched","comparison_basis":"net_of_itc" if claim_itc else "gross_cash",
        "known_cash_subtotal_paise":known_cash_subtotal,
        "cash_total_paise":known_cash_subtotal+shipping if complete_cash and shipping is not None else None,
        "items_delta_paise":comparison_delta if complete_comparison else None,"shipping_delta_paise":shipping_delta,
        "lines":lines,"issues":issues,"receipt_comparison":"Recorded receipt snapshot when this invoice was entered"}


def supplier_summary(records):
    grouped = {}
    for record in records:
        if record["kind"]!="supplier_observation": continue
        group=grouped.setdefault(record["supplier_domain"],{"supplier_domain":record["supplier_domain"],"observations":[],"ratings":[],"days":[]})
        group["observations"].append(record)
        if record["payload"].get("quality_rating") is not None:group["ratings"].append(record["payload"]["quality_rating"])
        if record["payload"].get("delivery_days") is not None:group["days"].append(record["payload"]["delivery_days"])
    result=[]
    for group in grouped.values():
        def mean(values):
            return str((Decimal(sum(values))/len(values)).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP)) if values else None
        result.append({"supplier_domain":group["supplier_domain"],"observation_count":len(group["observations"]),
            "quality_sample_count":len(group["ratings"]),"average_quality_rating":mean(group["ratings"]),
            "delivery_sample_count":len(group["days"]),"average_delivery_days":mean(group["days"]),
            "observations":group["observations"],"source":"Buyer-recorded observations in this project; no inferred supplier ratings"})
    return result


@router.get("/projects/{project_id}/purchasing")
async def purchasing_history(project_id:str,store=Depends(get_store)):
    records=await list_records(store,project_id)
    orders=[{**r,"received_quantities":received_quantities(records,r["id"])} for r in records if r["kind"]=="purchase_order"]
    invoices=[{**r,"reconciliation":reconcile_invoice(order,r)} for r in records if r["kind"]=="invoice"
        for order in orders if order["id"]==r["parent_id"]]
    return {"orders":orders,"receipts":[r for r in records if r["kind"]=="receipt"],"invoices":invoices,
        "suppliers":supplier_summary(records),"scope":"Buyer-recorded history for this project"}


@router.post("/projects/{project_id}/purchase-orders",status_code=201)
async def create_purchase_order(project_id:str,body:PurchaseOrderBody,store=Depends(get_store)):
    project=await store.get_project(project_id)
    if not project:raise HTTPException(404,"Project not found")
    opt=await store.get_latest_optimisation(project_id)
    plan=next((p for p in opt.plans if p.id==body.plan_id),None) if opt else None
    draft=next((d for d in await store.list_action_drafts(project_id) if d.id==body.draft_id),None)
    if not plan or not draft or not draft.user_approved or draft.plan_id!=body.plan_id or draft.input_revision!=project.input_revision:
        raise HTTPException(409,"Choose a current plan with an explicitly approved matching action draft")
    if draft.draft_type not in {"po_draft","approval_summary"}:
        raise HTTPException(409,"Approve a PO draft or approval summary before creating a purchase handoff")
    if (plan.decision_readiness!="ready" or plan.is_partial or plan.unverified_charge_flags) and len((body.exception_reason or "").strip())<10:
        raise HTTPException(409,"This plan has unresolved conditions. Record an explicit exception reason before handoff.")
    lines=[line.model_dump(mode="json") for line in plan.line_items if line.supplier_domain==body.supplier_domain]
    if not lines:raise HTTPException(422,"Selected supplier is not in this plan")
    payload={"plan_id":plan.id,"draft_id":draft.id,"input_revision":project.input_revision,
        "draft_snapshot":draft.model_dump(mode="json"),"plan_snapshot":plan.model_dump(mode="json"),
        "constraints":store.decode_project_state(project)["constraints"].model_dump(mode="json"),
        "lines":lines,"exception_reason":body.exception_reason,"status":"manual_handoff"}
    return await append_record(store,project_id,"purchase_order",body.supplier_domain,payload,
        f"{draft.id}:{draft.revision}:{body.supplier_domain}")


async def find_order(store,project_id,order_id):
    order=next((r for r in await list_records(store,project_id) if r["id"]==order_id and r["kind"]=="purchase_order"),None)
    if not order:raise HTTPException(404,"Purchase order not found")
    return order


@router.post("/projects/{project_id}/purchase-orders/{order_id}/receipts",status_code=201)
async def record_receipt(project_id:str,order_id:str,body:ReceiptBody,store=Depends(get_store)):
    order=await find_order(store,project_id,order_id)
    return await append_record(store,project_id,"receipt",order["supplier_domain"],body.model_dump(mode="json"),
        f"{order_id}:{body.reference}",parent_id=order_id)


@router.post("/projects/{project_id}/purchase-orders/{order_id}/invoices",status_code=201)
async def record_invoice(project_id:str,order_id:str,body:InvoiceBody,store=Depends(get_store)):
    order=await find_order(store,project_id,order_id)
    ids={line["offer_id"] for line in order["payload"]["lines"]}
    if any(line.offer_id not in ids for line in body.lines):raise HTTPException(422,"Invoice has an item outside this order")
    record=await append_record(store,project_id,"invoice",order["supplier_domain"],body.model_dump(mode="json"),
        f"{order_id}:{body.invoice_number}",parent_id=order_id)
    return {**record,"reconciliation":reconcile_invoice(order,record)}


@router.post("/projects/{project_id}/supplier-observations",status_code=201)
async def record_supplier_observation(project_id:str,body:SupplierObservationBody,store=Depends(get_store)):
    if body.source_url:
        try:validate_public_url(body.source_url,resolve_dns=False)
        except SecurityValidationError as exc:raise HTTPException(422,str(exc)) from exc
    return await append_record(store,project_id,"supplier_observation",body.supplier_domain,
        {**body.model_dump(mode="json"),"extraction_method":"user_provided"},body.reference)

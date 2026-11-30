"""SourcePilot FastAPI v1 Routes & SSE Live Research Stream."""

import asyncio
import base64
import csv
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import uuid
from weakref import WeakValueDictionary
from typing import Any, AsyncGenerator, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from app.agents.llm_adapter import LLMAdapter
from app.config import get_settings
from app.db.store import ProjectStore
from app.db.factory import open_store
from app.security.auth import AuthenticatedUser, get_current_user
from app.security.project_permissions import enforce_project_permission
from app.fixtures.demo_data import (
    DEMO_INFLATED_QUOTATION_TEXT,
    DEMO_NATURAL_LANGUAGE_PROMPT,
    DEMO_PROJECT_TITLE,
    build_demo_dataset,
)
from app.normalisation.landed_cost import paise_to_inr_str
from app.optimiser.solver import optimise_procurement, rebalance_procurement
from app.quotation.auditor import (
    enrich_quotation_with_market_benchmarks,
    parse_and_audit_quotation,
)
from app.rescue.engine import run_procurement_rescue
from app.research.coordinator import ResearchOrchestrator  # noqa: F401 (monkeypatched by integration tests)
from app.schemas import (
    ActionDraftResponse,
    ActionDraftUpdate,
    OptimisationWeights,
    ExtractionDraftResponse,
    ProjectConstraints,
    RequirementSpec,
    RescuePerturbation,
    ScrapingdogTelemetrySummary,
)
from app.scrapingdog.client import ScrapingdogClient
from app.security.guards import (
    SecurityValidationError,
    sanitize_csv_cell,
    validate_public_url,
    validate_uploaded_file,
    redact_provider_secrets,
)


router = APIRouter(prefix="/api/v1", dependencies=[Depends(get_current_user), Depends(enforce_project_permission)])


async def _read_document_upload(file: UploadFile, max_bytes: int) -> bytes:
    # Read only one byte beyond the limit, even when Content-Length is absent.
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(413, f"File exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.")
    return content


def _require_extractable_document(llm: LLMAdapter, filename: str, content: bytes) -> str:
    if not filename.lower().endswith((".txt", ".csv", ".xlsx", ".pdf")):
        raise HTTPException(422, "Use TXT, CSV, XLSX or a text PDF. Photographs and scanned PDFs need OCR first; paste their text instead.")
    try:
        text = llm.parse_document_to_text(filename, content)
    except Exception as exc:
        raise HTTPException(422, "This document could not be read. Check its format or paste the item rows.") from exc
    if not text.strip():
        raise HTTPException(422, "No text found. Scanned PDFs need OCR first; paste the quotation or item text instead.")
    return text

# In-memory SSE queues per active research run
_RUN_QUEUES: Dict[str, asyncio.Queue[Optional[Dict[str, Any]]]] = {}
_RUN_OWNERS: Dict[str, str] = {}
_PROJECT_LOCKS: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
_BENCHMARK_CACHE: Dict[str, Dict[str, Any]] = {}
_BENCHMARK_LOCK = asyncio.Lock()


async def serialise_project_changes(project_id: str) -> AsyncGenerator[None, None]:
    # Rapid slider requests persist in arrival order, and cannot race requirement edits.
    lock = _PROJECT_LOCKS.setdefault(project_id, asyncio.Lock())
    async with lock:
        yield


async def get_store(user: AuthenticatedUser = Depends(get_current_user)) -> AsyncGenerator[ProjectStore, None]:
    async with open_store(user) as store:
        yield store


class UpdateRequirementsBody(BaseModel):
    requirements: List[RequirementSpec] = Field(min_length=1, max_length=200)
    constraints: ProjectConstraints
    confirm_for_research: bool = True
    expected_revision: Optional[str] = None

    @model_validator(mode="after")
    def unique_ids(self):
        ids = [r.id for r in self.requirements if r.id]
        if len(ids) != len(set(ids)):
            raise ValueError("Requirement IDs must be unique")
        if any(not r.item_name.strip() for r in self.requirements):
            raise ValueError("Item names cannot be blank")
        return self


class ResearchStartBody(BaseModel):
    credit_budget: Optional[int] = Field(default=None, ge=1, le=10000)
    use_demo_fallback_if_unconfigured: bool = False
    idempotency_key: Optional[str] = Field(default=None, max_length=100)
    depth: Literal["standard", "deep_market_scan"] = "standard"


class CreateProjectBody(UpdateRequirementsBody):
    title: str = Field(min_length=1, max_length=200)
    is_template: bool = False

    @model_validator(mode="after")
    def nonblank_title(self):
        if not self.title.strip():
            raise ValueError("Project title cannot be blank")
        return self


class ProjectMetadataBody(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    archived: Optional[bool] = None


class OverrideOfferBody(BaseModel):
    approved: Optional[bool] = None
    dismissed: Optional[bool] = None
    reason: str = "Updated by buyer"
    expected_revision: Optional[str] = None


class OptimiseBody(BaseModel):
    weights: Optional[OptimisationWeights] = None
    allow_partial: bool = True
    expected_revision: Optional[str] = None


class ActionGenerateBody(BaseModel):
    plan_id: Optional[str] = None
    draft_type: Literal["rfq", "negotiation_email", "clarification", "po_draft", "approval_summary"] = "rfq"
    supplier_domain: Optional[str] = None


@router.get("/health")
async def health() -> Dict[str, Any]:
    settings = get_settings()
    sd_client = ScrapingdogClient()
    llm = LLMAdapter()
    return {
        "status": "ok",
        "auth_configured": bool(settings.supabase_url and settings.supabase_publishable_key),
        "storage_backend": "supabase" if settings.auth_mode == "supabase" else "local",
        "scrapingdog_configured": sd_client.has_api_key,
        "llm_configured": llm.is_available,
        "llm_model": settings.gemini_model,
    }


@router.get("/auth/me")
async def current_account(user: AuthenticatedUser = Depends(get_current_user)) -> Dict[str, Any]:
    return {"id": user.id, "email": user.email, "storage_backend": "supabase" if get_settings().auth_mode == "supabase" else "local"}


@router.get("/activity")
async def recent_activity(project_id: Optional[str] = None, store: ProjectStore = Depends(get_store)) -> Dict[str, Any]:
    if hasattr(store, "list_activity"):
        return {"events": await store.list_activity(project_id)}
    return {"events": [], "note": "Activity tracking is available with Supabase storage"}


@router.get("/ready")
async def readiness(store: ProjectStore = Depends(get_store)) -> Dict[str, Any]:
    await store.list_projects()
    return {"ready": True, "database": "reachable", "authentication": "verified"}


@router.get("/usage")
async def buyer_usage(store: ProjectStore = Depends(get_store)) -> Dict[str, Any]:
    from app.scrapingdog.budget import provider_usage
    return await provider_usage(store)


@router.get("/projects")
async def list_projects(store: ProjectStore = Depends(get_store)) -> Dict[str, Any]:
    return {"projects": await store.list_projects()}


@router.post("/projects", status_code=201)
async def create_reviewed_project(body: CreateProjectBody, store: ProjectStore = Depends(get_store)) -> Dict[str, str]:
    project_id = str(uuid.uuid4())
    for requirement in body.requirements:
        if not requirement.id:
            requirement.id = str(uuid.uuid4())
    await store.create_project(project_id, body.title.strip(), "bom_template" if body.is_template else "reviewed_import", body.requirements, body.constraints, [], status="confirmed")
    return {"project_id": project_id, "title": body.title.strip()}


@router.post("/projects/{project_id}/duplicate", status_code=201)
async def duplicate_project(project_id: str, store: ProjectStore = Depends(get_store)) -> Dict[str, str]:
    row = await store.get_project(project_id)
    if not row:
        raise HTTPException(404, "Project not found")
    state = store.decode_project_state(row)
    new_id = str(uuid.uuid4())
    requirements = [r.model_copy(update={"id": str(uuid.uuid4()), "approved_alternative_ids": []}) for r in state["requirements"]]
    await store.create_project(new_id, f"{row.title} (copy)"[:200], "reviewed_import", requirements, state["constraints"], [], status="draft")
    return {"project_id": new_id, "title": f"{row.title} (copy)"[:200]}


@router.patch("/projects/{project_id}")
async def update_project_metadata(project_id: str, body: ProjectMetadataBody, store: ProjectStore = Depends(get_store)) -> Dict[str, Any]:
    if body.title is not None and not body.title.strip():
        raise HTTPException(422, "Project title cannot be blank")
    row = await store.update_project_metadata(project_id, title=body.title.strip() if body.title else None, archived=body.archived)
    if row is None:
        raise HTTPException(404, "Project not found")
    return {"project_id": project_id, "title": row.title, "archived": row.archived}


@router.get("/projects/{project_id}/history")
async def project_history(project_id: str, store: ProjectStore = Depends(get_store)) -> Dict[str, Any]:
    if not await store.get_project(project_id):
        raise HTTPException(404, "Project not found")
    return {"runs": [run.model_dump(mode="json") for run in await store.list_optimisation_history(project_id)]}


@router.get("/benchmarks/demo")
async def demo_comparison(scenario: Literal["pilot_batch", "lab_restock"] = "pilot_batch") -> Dict[str, Any]:
    """Read-only deterministic benchmark; never creates a project or uses live credits."""
    async with _BENCHMARK_LOCK:
        if scenario not in _BENCHMARK_CACHE:
            reqs, constraints, offers, matches = build_demo_dataset()
            if scenario == "pilot_batch":
                reqs = [req.model_copy(update={"quantity": 1}) for req in reqs]
            opt = await asyncio.to_thread(optimise_procurement, "demo-benchmark", reqs, offers, matches, constraints)
            _BENCHMARK_CACHE[scenario] = {"is_demo_cached": True, "scenario": scenario, "optimisation": opt.model_dump(mode="json")}
        return _BENCHMARK_CACHE[scenario]


@router.get("/projects/{project_id}")
async def get_project_detail(
    project_id: str, store: ProjectStore = Depends(get_store)
) -> Dict[str, Any]:
    row = await store.get_project(project_id)
    if not row:
        raise HTTPException(status_code=404, detail="Project not found")
    state = store.decode_project_state(row)
    latest_opt = await store.get_latest_optimisation(project_id)
    drafts = await store.list_action_drafts(project_id)
    return redact_provider_secrets({
        **{
            "id": state["id"],
            "title": state["title"],
            "source_type": state["source_type"],
            "status": state["status"],
            "input_revision": state["input_revision"],
            "archived": state["archived"],
            "role": await store.get_project_role(project_id),
            "requirements": [r.model_dump(mode="json") for r in state["requirements"]],
            "constraints": state["constraints"].model_dump(mode="json"),
            "clarifications": state["clarifications"],
            "offers_by_req": {
                k: [o.model_dump(mode="json") for o in v]
                for k, v in state["offers_by_req"].items()
            },
            "matches_by_offer": {
                k: m.model_dump(mode="json") for k, m in state["matches_by_offer"].items()
            },
            "quotation": state["quotation"].model_dump(mode="json") if state["quotation"] else None,
            "telemetry": state["telemetry"].model_dump(mode="json") if state["telemetry"] else None,
            "optimisation": latest_opt.model_dump(mode="json") if latest_opt else None,
            "action_drafts": [d.model_dump(mode="json") for d in drafts],
        }
    })


@router.post("/projects/extract-requirements", response_model=ExtractionDraftResponse)
async def extract_requirements(
    text: str = Form(default=""),
    urls: str = Form(default=""),
    file: Optional[UploadFile] = File(default=None),
    preview: bool = Form(default=False),
    store: ProjectStore = Depends(get_store),
) -> ExtractionDraftResponse:
    settings = get_settings()
    llm = LLMAdapter()
    file_bytes: Optional[bytes] = None
    filename: Optional[str] = None

    if file is not None:
        raw = await _read_document_upload(file, settings.max_upload_bytes)
        try:
            validate_uploaded_file(file.filename or "upload", raw, settings.max_upload_bytes)
        except SecurityValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        file_bytes = raw
        filename = file.filename
        _require_extractable_document(llm, filename or "upload", raw)

    # Validate user-submitted URLs against SSRF
    url_list: List[str] = []
    for line in urls.splitlines():
        u = line.strip()
        if not u:
            continue
        try:
            url_list.append(validate_public_url(u, resolve_dns=False))
        except SecurityValidationError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid URL '{u}': {exc}") from exc

    combined_input = text.strip()
    if url_list:
        combined_input += "\nProduct URLs:\n" + "\n".join(url_list)

    if not combined_input and not file_bytes:
        raise HTTPException(status_code=400, detail="Provide natural language text, URLs, or a BOM file.")

    try:
        title, reqs, constraints, clarifications, method = llm.extract_requirements(
            combined_input, csv_bytes=file_bytes, filename=filename
        )
    except ValueError as exc:
        raise HTTPException(422, "Extracted quantities or constraints are outside the supported range. Review the item rows and retry.") from exc
    if not reqs:
        raise HTTPException(422, "No usable items were extracted. Paste structured item names and quantities or review the file format.")
    project_id = str(uuid.uuid4())
    for r in reqs:
        if not r.id:
            r.id = str(uuid.uuid4())

    source_type = "csv" if (filename and filename.lower().endswith(".csv")) else "natural_language"
    if not preview:
        await store.create_project(
            project_id=project_id,
            title=title,
            source_type=source_type,
            requirements=reqs,
            constraints=constraints,
            clarifications=clarifications,
            status="draft",
        )

    return ExtractionDraftResponse(
        project_id=project_id,
        title=title,
        requirements=reqs,
        constraints=constraints,
        clarifications_needed=clarifications,
        extraction_method=method,
    )


@router.post("/projects/load-demo")
async def load_demo_benchmark(
    include_quotation: bool = True,
    store: ProjectStore = Depends(get_store),
) -> Dict[str, Any]:
    """Load the explicitly labelled 10-SKU university lab demo dataset & run CP-SAT."""
    reqs, constraints, offers_by_req, matches_by_offer = build_demo_dataset()
    project_id = str(uuid.uuid4())

    llm = LLMAdapter()
    quotation = None
    if include_quotation:
        q_report, _ = parse_and_audit_quotation(
            project_id, DEMO_INFLATED_QUOTATION_TEXT, llm, redact_pii=True
        )
        quotation = enrich_quotation_with_market_benchmarks(
            q_report, reqs, offers_by_req, matches_by_offer
        )

    await store.create_project(
        project_id=project_id,
        title=DEMO_PROJECT_TITLE,
        source_type="demo_snapshot",
        requirements=reqs,
        constraints=constraints,
        clarifications=[],
        status="confirmed",
        quotation=quotation,
    )

    opt = optimise_procurement(
        project_id=project_id,
        requirements=reqs,
        offers_by_req=offers_by_req,
        matches_by_offer=matches_by_offer,
        constraints=constraints,
    )
    telemetry = ScrapingdogTelemetrySummary(
        account_credits_remaining=None,
        account_concurrency_limit=None,
        account_status_note="Offline Demonstration Snapshot (0 live credits consumed)",
        requests_made=0,
        successful_requests=0,
        failed_requests=0,
        cache_hits=sum(len(v) for v in offers_by_req.values()),
        credits_consumed=0,
        credit_accounting_note="Explicitly labelled offline demonstration snapshot; click 'Run Live Scrapingdog Research' to fetch live web data.",
        by_endpoint={},
        sources_discovered=sum(len(v) for v in offers_by_req.values()),
        offers_extracted=sum(len(v) for v in offers_by_req.values()),
        duplicates_removed=0,
        incompatible_rejected=sum(
            1 for m in matches_by_offer.values() if m.match_status.value == "incompatible"
        ),
        evidence_coverage_pct=0,
        research_duration_ms=0,
        optimisation_duration_ms=opt.duration_ms,
        logs=[],
    )

    created = await store.get_project(project_id)
    await store.save_research_and_optimisation(
        project_id=project_id,
        offers_by_req=offers_by_req,
        matches_by_offer=matches_by_offer,
        telemetry=telemetry,
        opt=opt,
        expected_revision=created.input_revision,
        quotation=quotation,
    )

    return {
        "project_id": project_id,
        "title": DEMO_PROJECT_TITLE,
        "demo_prompt": DEMO_NATURAL_LANGUAGE_PROMPT,
        "is_demo_cached": True,
        "optimisation": opt.model_dump(mode="json"),
    }


@router.put("/projects/{project_id}/requirements")
async def update_requirements(
    project_id: str,
    body: UpdateRequirementsBody,
    store: ProjectStore = Depends(get_store),
    _lock: None = Depends(serialise_project_changes),
) -> Dict[str, Any]:
    status = "confirmed" if body.confirm_for_research else "draft"
    row = await store.update_requirements(
        project_id, body.requirements, body.constraints, status=status, expected_revision=body.expected_revision
    )
    if not row:
        raise HTTPException(status_code=404, detail="Project not found")
    estimated_credits = len(body.requirements) * 18
    return {
        "project_id": project_id,
        "status": status,
        "estimated_credits": estimated_credits,
        "input_revision": row.input_revision,
    }


@router.post("/quotations/audit")
async def audit_quotation(
    text: str = Form(default=""),
    redact_pii: bool = Form(default=True),
    file: Optional[UploadFile] = File(default=None),
    preview: bool = Form(default=False),
    store: ProjectStore = Depends(get_store),
) -> Dict[str, Any]:
    settings = get_settings()
    llm = LLMAdapter()
    raw_text = text.strip()

    if file is not None:
        content = await _read_document_upload(file, settings.max_upload_bytes)
        try:
            validate_uploaded_file(file.filename or "quote", content, settings.max_upload_bytes)
        except SecurityValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        parsed_doc = _require_extractable_document(llm, file.filename or "quote.pdf", content)
        raw_text = f"{raw_text}\n{parsed_doc}".strip()

    if not raw_text:
        raise HTTPException(status_code=400, detail="Provide quotation text or a valid PDF/CSV/XLSX file.")

    project_id = str(uuid.uuid4())
    try:
        report, reqs = parse_and_audit_quotation(
            project_id=project_id,
            raw_text=raw_text,
            llm=llm,
            redact_pii=redact_pii,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not report.lines:
        raise HTTPException(
            status_code=422,
            detail="Could not extract quotation line items. Verify format or paste structured rows.",
        )

    await store.create_project(
        project_id=project_id,
        title=f"Quotation Audit — {report.supplier_name_raw or 'Vendor Quote'}",
        source_type="quotation",
        requirements=reqs,
        constraints=ProjectConstraints(require_gst_invoice=True),
        clarifications=[],
        status="quotation_preview" if preview else "confirmed",
        quotation=report,
    )

    return {
        "project_id": project_id,
        "quotation_id": report.quotation_id,
        "audit_report": report.model_dump(mode="json"),
        "requirements": [r.model_dump(mode="json") for r in reqs],
    }


@router.post("/quotations/{project_id}/confirm")
async def confirm_quotation_preview(project_id: str, store: ProjectStore = Depends(get_store)) -> Dict[str, str]:
    row = await store.get_project(project_id)
    if not row:
        raise HTTPException(404, "Quotation preview not found")
    state = store.decode_project_state(row)
    if not state["quotation"] or state["source_type"] != "quotation":
        raise HTTPException(409, "This project has no quotation preview to confirm")
    if state["status"] not in {"quotation_preview", "confirmed"}:
        raise HTTPException(409, "This quotation has changed. Review its workspace before confirmation.")
    await store.update_requirements(project_id, state["requirements"], state["constraints"],
        status="confirmed", expected_revision=state["input_revision"])
    return {"project_id": project_id}


@router.post("/projects/{project_id}/research")
async def start_research(project_id: str, body: ResearchStartBody = ResearchStartBody(),
    store: ProjectStore = Depends(get_store), user: AuthenticatedUser = Depends(get_current_user)) -> Dict[str, Any]:
    from app.research.jobs import launch_research_job
    from app.scrapingdog.budget import budgeted_client
    row = await store.get_project(project_id)
    if not row:
        raise HTTPException(404, "Project not found")
    state = store.decode_project_state(row)
    client = budgeted_client(user, body.credit_budget)
    if not client.has_api_key:
        raise HTTPException(503, "SCRAPINGDOG_API_KEY is not configured. Use the explicitly labelled offline sample instead.")
    run = await store.create_research_run(project_id, str(uuid.uuid4()), state["input_revision"], body.idempotency_key)
    if run.pop("_created", False):
        launch_research_job(user, project_id, state, client, run["id"], depth=body.depth)
    return {"research_run_id": run["id"], "stream_url": f"/api/v1/research/{run['id']}/events", "status": run["status"]}


@router.get("/projects/{project_id}/research/latest")
async def latest_research(project_id: str, store: ProjectStore = Depends(get_store)) -> Dict[str, Any]:
    if not await store.get_project(project_id):
        raise HTTPException(404, "Project not found")
    return {"run": await store.get_active_research_run(project_id)}


@router.get("/research/{run_id}")
async def research_status(run_id: str, store: ProjectStore = Depends(get_store)) -> Dict[str, Any]:
    run = await store.get_research_run(run_id)
    if not run:
        raise HTTPException(404, "Research run not found")
    run.pop("_created", None)
    return run


@router.post("/research/{run_id}/cancel")
async def cancel_research(run_id: str, store: ProjectStore = Depends(get_store)) -> Dict[str, Any]:
    run = await store.get_research_run(run_id)
    if not run:
        raise HTTPException(404, "Research run not found")
    await store.require_project_permission(run["project_id"], "write")
    if run["status"] != "running":
        return {"status": run["status"]}
    await store.finish_research_run(run_id, "cancelled", error="Cancelled by buyer. Already dispatched provider requests may have incurred credits.")
    return {"status": "cancelled"}


@router.get("/research/{run_id}/events")
async def stream_research_events(run_id: str, after: int = Query(default=0, ge=0),
    last_event_id: Optional[str] = Header(default=None),
    user: AuthenticatedUser = Depends(get_current_user), store: ProjectStore = Depends(get_store)) -> StreamingResponse:
    if not await store.get_research_run(run_id):
        raise HTTPException(404, "Research run not found")
    try:
        cursor = max(after, int(last_event_id or 0))
    except ValueError as exc:
        raise HTTPException(422, "Invalid event cursor") from exc
    async def events():
        nonlocal cursor
        while True:
            async with open_store(user) as current:
                run = await current.get_research_run(run_id)
                if not run:
                    break
                rows = await current.list_research_events(run_id, after_sequence=cursor)
            for event in rows:
                cursor = event["sequence"]
                yield f"id: {cursor}\nevent: {event['event']}\ndata: {json.dumps(event['data'])}\n\n"
            if run["status"] != "running" and cursor >= run["last_sequence"]:
                yield f"event: done\ndata: {json.dumps({'status': run['status'], 'error': run.get('error')})}\n\n"
                break
            yield ": keepalive\n\n"
            await asyncio.sleep(.5)
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/projects/{project_id}/offers/{offer_id}/override")
async def override_offer_match(
    project_id: str,
    offer_id: str,
    body: OverrideOfferBody,
    store: ProjectStore = Depends(get_store),
    _lock: None = Depends(serialise_project_changes),
) -> Dict[str, Any]:
    row = await store.get_project(project_id)
    if not row:
        raise HTTPException(status_code=404, detail="Project not found")
    state = store.decode_project_state(row)
    if body.expected_revision and body.expected_revision != state["input_revision"]:
        raise HTTPException(409, "Project inputs changed. Reload before updating this offer.")
    matches = state["matches_by_offer"]
    if offer_id not in matches:
        raise HTTPException(status_code=404, detail="Offer match evaluation not found")
    current_match = matches[offer_id]
    update_fields: Dict[str, Any] = {}
    action_label = "Buyer override"
    if body.dismissed is not None:
        update_fields["user_dismissed"] = body.dismissed
        if body.dismissed:
            update_fields["user_override_approved"] = False
            action_label = "Buyer dismissed"
        else:
            action_label = "Buyer restored"
    if body.approved is not None:
        update_fields["user_override_approved"] = body.approved
        if body.approved:
            update_fields["user_dismissed"] = False
            action_label = "Buyer override"
    update_fields["decision_reason"] = f"{current_match.decision_reason} [{action_label}: {body.reason}]"
    updated = current_match.model_copy(update=update_fields)
    matches[offer_id] = updated
    previous = await store.get_latest_optimisation(project_id)
    opt = await asyncio.to_thread(
        optimise_procurement, project_id, state["requirements"], state["offers_by_req"],
        matches, state["constraints"],
        weights=previous.applied_weights.model_dump() if previous and previous.applied_weights else None,
    )
    # The same transaction saves the decision and its derived plan, using the
    # revision produced by the saved offers. Never recalculate from a stale tab.
    await store.save_research_and_optimisation(
        project_id, state["offers_by_req"], matches, state["telemetry"], opt,
        quotation=state["quotation"], expected_revision=state["input_revision"],
    )
    saved = await store.get_project(project_id)
    return {**updated.model_dump(mode="json"), "input_revision": saved.input_revision,
            "optimisation": opt.model_dump(mode="json")}


@router.post("/projects/{project_id}/optimise")
async def run_optimise(
    project_id: str,
    body: OptimiseBody = OptimiseBody(),
    store: ProjectStore = Depends(get_store),
    _lock: None = Depends(serialise_project_changes),
) -> Dict[str, Any]:
    row = await store.get_project(project_id)
    if not row:
        raise HTTPException(status_code=404, detail="Project not found")
    state = store.decode_project_state(row)

    if body.expected_revision and body.expected_revision != state["input_revision"]:
        raise HTTPException(409, "Project inputs changed. Reload and review before solving.")
    previous = await store.get_latest_optimisation(project_id) if body.weights else None
    if body.weights and previous and any(not p.is_partial for p in previous.plans):
        opt = await asyncio.to_thread(
            rebalance_procurement, previous, state["requirements"], state["offers_by_req"],
            state["matches_by_offer"], state["constraints"], body.weights.model_dump(),
        )
    else:
        opt = await asyncio.to_thread(
            optimise_procurement, project_id=project_id,
            requirements=state["requirements"], offers_by_req=state["offers_by_req"],
            matches_by_offer=state["matches_by_offer"], constraints=state["constraints"],
            weights=body.weights.model_dump() if body.weights else None,
            allow_partial=body.allow_partial,
        )
    await store.save_optimisation(opt, expected_revision=state["input_revision"])
    return opt.model_dump(mode="json")


@router.post("/projects/{project_id}/rescue")
async def rescue_procurement(
    project_id: str,
    perturbations: RescuePerturbation,
    store: ProjectStore = Depends(get_store),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    row = await store.get_project(project_id)
    if not row:
        raise HTTPException(status_code=404, detail="Project not found")
    state = store.decode_project_state(row)
    latest_opt = await store.get_latest_optimisation(project_id)
    baseline = None
    if latest_opt and latest_opt.plans:
        baseline = next((p for p in latest_opt.plans if p.is_recommended), latest_opt.plans[0])

    from app.scrapingdog.budget import budgeted_client
    sd_client = budgeted_client(user, 60)
    rescue = await run_procurement_rescue(
        project_id=project_id,
        requirements=state["requirements"],
        offers_by_req=state["offers_by_req"],
        matches_by_offer=state["matches_by_offer"],
        constraints=state["constraints"],
        baseline_plan=baseline,
        perturbations=perturbations,
        scrapingdog_client=sd_client if sd_client.has_api_key else None,
    )
    await store.save_rescue(project_id, rescue)
    return rescue.model_dump(mode="json")


@router.post("/projects/{project_id}/actions/generate", response_model=ActionDraftResponse, status_code=201)
async def generate_action_draft(
    project_id: str,
    body: ActionGenerateBody,
    store: ProjectStore = Depends(get_store),
) -> ActionDraftResponse:
    row = await store.get_project(project_id)
    if not row:
        raise HTTPException(status_code=404, detail="Project not found")
    state = store.decode_project_state(row)
    latest_opt = await store.get_latest_optimisation(project_id)
    llm = LLMAdapter()

    plan = None
    if latest_opt and latest_opt.plans:
        if body.plan_id:
            plan = next((p for p in latest_opt.plans if p.id == body.plan_id), None)
            if plan is None:
                raise HTTPException(409, "This plan has changed. Reload and select the current plan before drafting.")
        if not plan:
            plan = next((p for p in latest_opt.plans if p.is_recommended), latest_opt.plans[0])
    elif body.plan_id:
        raise HTTPException(409, "This plan is no longer current. Review the latest requirements and solve again.")

    sup_name = body.supplier_domain or "Supplier"
    cited_urls: List[str] = []
    context: Dict[str, Any] = {}

    if body.draft_type == "negotiation_email" and state["quotation"]:
        q = state["quotation"]
        sup_name = q.supplier_name_raw or sup_name
        findings = []
        for ln in q.lines:
            if ln.audit_classification.value in {
                "verified_discrepancy",
                "potential_savings",
                "missing_info",
                "non_equivalent",
                "requires_clarification",
            }:
                findings.append({"item": ln.raw_description, "note": ln.audit_notes})
                if ln.market_benchmark_url:
                    cited_urls.append(ln.market_benchmark_url)
        context = {
            "quotation_total": paise_to_inr_str(q.computed_total_paise),
            "arithmetic_discrepancy": paise_to_inr_str(q.arithmetic_discrepancy_paise),
            "findings": findings,
        }
    elif plan:
        lines = [
            li
            for li in plan.line_items
            if not body.supplier_domain or li.supplier_domain == body.supplier_domain
        ]
        if lines:
            sup_name = lines[0].supplier_name
        cited_urls = list({li.offer_url for li in lines})
        context = {
            "plan_strategy": plan.label,
            "total_known_cost": paise_to_inr_str(plan.total_known_cost_paise),
            "line_items": [li.model_dump(mode="json") for li in lines],
        }

    subject, body_md = llm.draft_action_document(body.draft_type, sup_name, context)
    draft = ActionDraftResponse(
        id=str(uuid.uuid4()),
        draft_type=body.draft_type,  # type: ignore[arg-type]
        supplier_domain=body.supplier_domain,
        subject=subject,
        body_markdown=body_md,
        cited_urls=cited_urls,
        user_approved=False,
        plan_id=plan.id if plan else None,
        input_revision=state["input_revision"],
    )
    await store.save_action_draft(project_id, draft)
    return draft


@router.patch("/projects/{project_id}/actions/{draft_id}", response_model=ActionDraftResponse)
async def update_action_draft(
    project_id: str, draft_id: str, body: ActionDraftUpdate,
    store: ProjectStore = Depends(get_store),
    user: AuthenticatedUser = Depends(get_current_user),
) -> ActionDraftResponse:
    draft = await store.update_action_draft(project_id, draft_id, body, approved_by=user.id)
    if draft is None:
        raise HTTPException(status_code=404, detail="Project or action draft not found")
    return draft


@router.post("/projects/{project_id}/offers/{offer_id}/screenshot")
async def capture_offer_screenshot(
    project_id: str, offer_id: str, store: ProjectStore = Depends(get_store),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Response:
    row = await store.get_project(project_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found")
    state = store.decode_project_state(row)
    offer = next((o for offers in state["offers_by_req"].values() for o in offers if o.id == offer_id), None)
    if offer is None:
        raise HTTPException(status_code=404, detail="Offer not found in project")
    from app.scrapingdog.budget import budgeted_client
    client = budgeted_client(user, 5)
    if not client.has_api_key:
        raise HTTPException(status_code=503, detail="SCRAPINGDOG_API_KEY is not configured. Screenshot capture requires 5 credits.")
    try:
        data, event = await client.screenshot(offer.offer_url)
    except SecurityValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not data or not event.success:
        raise HTTPException(status_code=502, detail="Scrapingdog screenshot capture failed. No visual proof available.")
    return Response(content=data, media_type="image/png", headers={
        "X-Credits-Consumed": str(event.credits_charged),
        "Content-Disposition": 'attachment; filename="offer-evidence.png"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })


@router.post("/projects/{project_id}/plans/{plan_id}/screenshots")
async def capture_plan_screenshots(
    project_id: str,
    plan_id: str,
    store: ProjectStore = Depends(get_store),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    row = await store.get_project(project_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Project not found")
    latest_opt = await store.get_latest_optimisation(project_id)
    if not latest_opt:
        raise HTTPException(status_code=409, detail="No current purchasing plan exists for this revision.")
    plan = next((p for p in latest_opt.plans if p.id == plan_id), None)
    if plan is None:
        raise HTTPException(status_code=409, detail="Selected plan is no longer current. Reload before capturing proofs.")

    targets: List[Tuple[str, str, str, str]] = []
    seen_urls: set[str] = set()
    for line in plan.line_items:
        if line.offer_url in seen_urls:
            continue
        seen_urls.add(line.offer_url)
        targets.append((line.offer_id, line.offer_url, line.item_name, line.supplier_name))

    if not targets:
        raise HTTPException(status_code=422, detail="Selected plan contains no offer URLs to capture.")

    from app.scrapingdog.budget import budgeted_client
    client = budgeted_client(user, 5 * len(targets))
    if not client.has_api_key:
        raise HTTPException(status_code=503, detail="SCRAPINGDOG_API_KEY is not configured. Visual proof capture requires 5 credits per listing.")

    async def _capture_one(offer_id: str, raw_url: str, item_name: str, supplier_name: str) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, str]]]:
        try:
            safe_url = validate_public_url(raw_url, resolve_dns=False)
            data, ev = await client.screenshot(safe_url)
            if data and ev.success:
                encoded = base64.b64encode(data).decode("ascii")
                return {
                    "offer_id": offer_id,
                    "item_name": item_name,
                    "supplier_name": supplier_name,
                    "source_url": safe_url,
                    "image_data_url": f"data:image/png;base64,{encoded}",
                    "captured_at": datetime.now(timezone.utc).isoformat(),
                }, None
            return None, {"offer_id": offer_id, "source_url": raw_url, "reason": ev.error_message or "Capture failed"}
        except Exception as exc:
            return None, {"offer_id": offer_id, "source_url": raw_url, "reason": str(exc)}

    results = await asyncio.gather(*[_capture_one(*t) for t in targets])
    proofs = [p for p, _ in results if p is not None]
    failed = [f for _, f in results if f is not None]
    return {
        "plan_id": plan_id,
        "credits_consumed": client.credits_consumed,
        "proofs": proofs,
        "failed": failed,
    }


@router.get("/suppliers/local")
async def discover_local_suppliers(query: str = Query(min_length=3, max_length=200), user: AuthenticatedUser = Depends(get_current_user)) -> Dict[str, Any]:
    query = query.strip()
    if len(query) < 3:
        raise HTTPException(status_code=422, detail="Enter a supplier category and city")
    from app.scrapingdog.budget import budgeted_client
    client = budgeted_client(user, 5)
    if not client.has_api_key:
        raise HTTPException(status_code=503, detail="SCRAPINGDOG_API_KEY is not configured. Local discovery requires 5 credits.")
    data, event = await client.google_maps(query)
    if not event.success or not isinstance(data, dict) or not isinstance(data.get("search_results"), list):
        raise HTTPException(status_code=502, detail="Scrapingdog Maps discovery failed. No distributor results available.")
    # Allowlist fields: provider follow-up URLs may contain the private API key.
    fields = ("title", "address", "phone", "website", "rating", "reviews_count", "place_id", "data_id")
    return {
        "query": query, "credits_consumed": event.credits_charged,
        "suppliers": [{key: result.get(key) for key in fields} for result in data["search_results"] if isinstance(result, dict)],
    }


@router.get("/suppliers/local/details")
async def get_local_supplier_details(
    data_id: Optional[str] = Query(default=None, max_length=200),
    place_id: Optional[str] = Query(default=None, max_length=200),
    include_reviews: bool = Query(default=True),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    clean_data_id = data_id.strip() if data_id else None
    clean_place_id = place_id.strip() if place_id else None
    if not clean_data_id and not clean_place_id:
        raise HTTPException(status_code=422, detail="Provide data_id or place_id for place details.")

    will_fetch_reviews = bool(include_reviews and clean_data_id)
    cap_needed = 15 if will_fetch_reviews else 5
    from app.scrapingdog.budget import budgeted_client
    client = budgeted_client(user, cap_needed)
    if not client.has_api_key:
        raise HTTPException(status_code=503, detail="SCRAPINGDOG_API_KEY is not configured. Place inspection requires 5–15 credits.")

    place_data, p_ev = await client.google_maps_places(data_id=clean_data_id, place_id=clean_place_id, country="in")
    if not p_ev.success or not isinstance(place_data, dict):
        raise HTTPException(status_code=502, detail="Scrapingdog Maps Places lookup failed.")

    raw_place = place_data.get("place_results") if isinstance(place_data.get("place_results"), dict) else place_data
    place_fields = ("title", "address", "phone", "website", "rating", "reviews_count", "type", "open_state", "hours", "place_id", "data_id")
    place_summary = {k: raw_place.get(k) for k in place_fields if k in raw_place}

    reviews: List[Dict[str, Any]] = []
    if will_fetch_reviews and clean_data_id:
        rev_data, r_ev = await client.google_maps_reviews(clean_data_id, results=5, sort_by="qualityScore")
        if r_ev.success and isinstance(rev_data, dict):
            raw_reviews = rev_data.get("reviews") or rev_data.get("reviews_results") or []
            if isinstance(raw_reviews, list):
                for r in raw_reviews[:5]:
                    if not isinstance(r, dict):
                        continue
                    user_info = r.get("user") if isinstance(r.get("user"), dict) else {}
                    reviews.append(
                        {
                            "author": user_info.get("name") or r.get("author") or "Verified reviewer",
                            "rating": r.get("rating"),
                            "date": r.get("date"),
                            "snippet": r.get("snippet") or r.get("text") or r.get("description") or "",
                        }
                    )

    return {
        "credits_consumed": client.credits_consumed,
        "place": place_summary,
        "reviews": reviews,
    }


class SupplierTrustBody(BaseModel):
    supplier_name: str = Field(min_length=2, max_length=200)
    supplier_domain: Optional[str] = Field(default=None, max_length=200)
    city: Optional[str] = Field(default=None, max_length=100)


@router.post("/suppliers/trust")
async def verify_supplier_trust(
    body: SupplierTrustBody,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """On-demand Google Maps Places + Reviews trust & contact check for any supplier (5–20 credits)."""
    from app.scrapingdog.budget import budgeted_client

    client = budgeted_client(user, 20)
    if not client.has_api_key:
        raise HTTPException(
            status_code=503,
            detail="SCRAPINGDOG_API_KEY is not configured. Supplier trust verification requires 5–20 credits.",
        )

    clean_domain = (body.supplier_domain or "").strip()
    clean_name = body.supplier_name.strip()
    if clean_domain and "." in clean_domain and clean_domain.lower() in clean_name.lower():
        search_target = clean_name
    elif clean_domain and "." in clean_domain:
        search_target = f"{clean_name} {clean_domain}"
    else:
        search_target = clean_name
    query = f"{search_target} {body.city.strip() if body.city else 'India'}".strip()

    maps_data, m_ev = await client.google_maps(query)
    if not m_ev.success or not isinstance(maps_data, dict):
        raise HTTPException(status_code=502, detail="Google Maps seller lookup failed.")
    results = maps_data.get("search_results") or []
    if not isinstance(results, list) or not results:
        return {
            "found": False,
            "query": query,
            "credits_consumed": client.credits_consumed,
            "place": None,
            "reviews": [],
        }

    top = next((r for r in results if isinstance(r, dict)), None)
    if not top:
        return {
            "found": False,
            "query": query,
            "credits_consumed": client.credits_consumed,
            "place": None,
            "reviews": [],
        }

    place_fields = ("title", "address", "phone", "website", "rating", "reviews_count", "type", "open_state", "hours", "place_id", "data_id")
    place_summary: Dict[str, Any] = {k: top.get(k) for k in place_fields if k in top}
    reviews: List[Dict[str, Any]] = []
    data_id = str(top.get("data_id") or "").strip() or None
    place_id = str(top.get("place_id") or "").strip() or None

    if data_id or place_id:
        p_data, p_ev = await client.google_maps_places(data_id=data_id, place_id=place_id, country="in")
        if p_ev.success and isinstance(p_data, dict):
            raw_place = p_data.get("place_results") if isinstance(p_data.get("place_results"), dict) else p_data
            for k in place_fields:
                if raw_place.get(k) is not None:
                    place_summary[k] = raw_place.get(k)

    if data_id:
        r_data, r_ev = await client.google_maps_reviews(data_id, results=5, sort_by="qualityScore")
        if r_ev.success and isinstance(r_data, dict):
            raw_reviews = r_data.get("reviews") or r_data.get("reviews_results") or []
            if isinstance(raw_reviews, list):
                for r in raw_reviews[:5]:
                    if not isinstance(r, dict):
                        continue
                    user_info = r.get("user") if isinstance(r.get("user"), dict) else {}
                    reviews.append(
                        {
                            "author": user_info.get("name") or r.get("author") or "Verified reviewer",
                            "rating": r.get("rating"),
                            "date": r.get("date"),
                            "snippet": r.get("snippet") or r.get("text") or r.get("description") or "",
                        }
                    )

    return {
        "found": True,
        "query": query,
        "credits_consumed": client.credits_consumed,
        "place": place_summary,
        "reviews": reviews,
    }


@router.get("/projects/{project_id}/export")
async def export_project(
    project_id: str,
    format: str = Query(default="csv", pattern="^(csv|md)$"),
    plan_id: Optional[str] = None,
    store: ProjectStore = Depends(get_store),
) -> Response:
    row = await store.get_project(project_id)
    if not row:
        raise HTTPException(status_code=404, detail="Project not found")
    state = store.decode_project_state(row)
    latest_opt = await store.get_latest_optimisation(project_id)
    if not latest_opt or not latest_opt.plans:
        if plan_id:
            raise HTTPException(409, "This plan is no longer current. Review the latest requirements before exporting.")
        raise HTTPException(status_code=400, detail="No optimised purchasing plan available to export.")

    plan = next((p for p in latest_opt.plans if p.id == plan_id), None) if plan_id else None
    if plan_id and plan is None:
        raise HTTPException(409, "This plan has changed. Reload before exporting.")
    if not plan:
        plan = next((p for p in latest_opt.plans if p.is_recommended), latest_opt.plans[0])

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "Item",
                "Supplier",
                "Domain",
                "Required Qty",
                "Quantity Unit",
                "Packs To Buy",
                "Pack Size",
                "Units Received",
                "Excess Units",
                "Line Subtotal (INR)",
                "Source URL",
            ]
        )
        for li in plan.line_items:
            writer.writerow(
                [
                    sanitize_csv_cell(li.item_name),
                    sanitize_csv_cell(li.supplier_name),
                    sanitize_csv_cell(li.supplier_domain),
                    li.required_quantity,
                    sanitize_csv_cell(li.required_unit),
                    li.packs_to_buy,
                    li.pack_size,
                    li.units_received,
                    li.excess_units,
                    f"{li.line_subtotal_paise / 100:.2f}",
                    sanitize_csv_cell(li.offer_url),
                ]
            )
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="sourcepilot_{project_id[:8]}.csv"'},
        )

    # Markdown approval summary
    md_lines = [
        f"# SourcePilot Purchasing Approval Summary — {state['title']}",
        "",
        f"- **Selected Strategy:** {plan.label}",
        f"- **Total Known Landed Cost:** {paise_to_inr_str(plan.total_known_cost_paise)}",
        f"- **Supplier Count:** {plan.supplier_count}",
        f"- **Evidence Confirmed Ratio:** {plan.evidence_confirmed_ratio}",
        "",
        "## Supplier-Wise Allocation",
        "",
        "| Item | Supplier | Qty Needed | Packs | Subtotal | Source |",
        "| :--- | :--- | ---: | ---: | ---: | :--- |",
    ]
    for li in plan.line_items:
        md_lines.append(
            f"| {li.item_name} | {li.supplier_name} | {li.required_quantity} | {li.packs_to_buy}x{li.pack_size} | {paise_to_inr_str(li.line_subtotal_paise)} | [Link]({li.offer_url}) |"
        )
    if plan.unverified_charge_flags:
        md_lines.extend(["", "## Unverified Flags & Conditions", ""])
        for fl in plan.unverified_charge_flags:
            md_lines.append(f"- {fl}")

    md_lines.extend(["", "## Review Conditions", "",
        f"- **Data source:** {'Offline demonstration snapshot' if any(o.is_demo_cached for offers in state['offers_by_req'].values() for o in offers) else 'Research evidence; verify retrieval timestamps'}",
        f"- **Partial plan:** {'Yes — uncovered requirements require review' if plan.is_partial else 'No'}",
        f"- **Budget:** {paise_to_inr_str(state['constraints'].budget_paise) if state['constraints'].budget_paise is not None else 'No cap'}",
    ])
    for supplier in plan.supplier_summaries:
        shipping = "Unknown — supplier confirmation required" if supplier.shipping_unknown else paise_to_inr_str(supplier.shipping_paise)
        md_lines.append(f"- {supplier.supplier_name}: shipping {shipping}; known order total {paise_to_inr_str(supplier.supplier_total_paise)}")
    drafts = await store.list_action_drafts(project_id)
    md_lines.extend(["", "## Action Draft Approvals", ""])
    for draft in drafts:
        md_lines.extend([f"### {draft.subject}", f"Status: {'Approved' if draft.user_approved else 'Awaiting approval'}", "", draft.body_markdown, ""])
    if not drafts:
        md_lines.append("No action drafts submitted for approval.")
    md_lines.extend(["", "Prepared by: __________________", "", "Approver / signature: __________________", "", "Date / department: __________________"])

    return PlainTextResponse(
        content="\n".join(md_lines),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="sourcepilot_{project_id[:8]}.md"'},
    )


@router.get("/telemetry/scrapingdog")
async def get_scrapingdog_telemetry(
    project_id: Optional[str] = None,
    store: ProjectStore = Depends(get_store),
) -> Dict[str, Any]:
    client = ScrapingdogClient()
    acct = await client.get_account_info()
    project_tel = None
    if project_id:
        row = await store.get_project(project_id)
        if row:
            st = store.decode_project_state(row)
            if st["telemetry"]:
                project_tel = st["telemetry"].model_dump(mode="json")
    return redact_provider_secrets({"account": acct, "project_telemetry": project_tel})


_LOCAL_ENV_PATH: Optional[Path] = None


def _resolve_root_env_path() -> Path:
    if _LOCAL_ENV_PATH is not None:
        return _LOCAL_ENV_PATH
    return Path(__file__).resolve().parents[4] / ".env"


def _mask_secret(value: str) -> Optional[str]:
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) <= 4:
        return "••••"
    return f"••••{trimmed[-4:]}"


def _upsert_env_file(env_path: Path, updates: Dict[str, Optional[str]]) -> None:
    """Safely insert, update, or clear selected keys in a local .env file."""
    existing_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    remaining = dict(updates)
    new_lines: List[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key, _ = line.split("=", 1)
        clean_key = key.strip()
        if clean_key in remaining:
            val = remaining.pop(clean_key)
            if val is not None:
                new_lines.append(f"{clean_key}={val}")
        else:
            new_lines.append(line)
    for key, val in remaining.items():
        if val is not None:
            new_lines.append(f"{key}={val}")
    env_path.write_text("\n".join(new_lines) + ("\n" if new_lines else ""), encoding="utf-8")


class IntegrationSettingsUpdate(BaseModel):
    scrapingdog_api_key: Optional[str] = Field(default=None, max_length=300)
    clear_scrapingdog_key: bool = False
    gemini_api_key: Optional[str] = Field(default=None, max_length=300)
    clear_gemini_key: bool = False
    gemini_model: Optional[str] = Field(default=None, min_length=3, max_length=100)
    scrapingdog_run_credit_budget: Optional[int] = Field(default=None, ge=1, le=10000)
    scrapingdog_daily_credit_budget: Optional[int] = Field(default=None, ge=1, le=100000)


def _serialize_integrations(settings) -> Dict[str, Any]:
    return {
        "app_env": settings.app_env,
        "auth_mode": settings.auth_mode,
        "allow_local_key_update": settings.app_env in {"development", "test"},
        "scrapingdog_configured": bool(settings.scrapingdog_api_key.strip()),
        "scrapingdog_key_hint": _mask_secret(settings.scrapingdog_api_key),
        "scrapingdog_run_credit_budget": settings.scrapingdog_run_credit_budget,
        "scrapingdog_daily_credit_budget": settings.scrapingdog_daily_credit_budget,
        "llm_configured": bool(settings.gemini_api_key.strip()),
        "llm_key_hint": _mask_secret(settings.gemini_api_key),
        "llm_model": settings.gemini_model,
    }


@router.get("/settings/integrations")
async def get_integration_settings(
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    _ = user
    return _serialize_integrations(get_settings())


@router.put("/settings/integrations")
async def update_integration_settings(
    body: IntegrationSettingsUpdate,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    _ = user
    settings = get_settings()
    if settings.app_env not in {"development", "test"}:
        raise HTTPException(
            status_code=403,
            detail="Runtime API key editing is disabled in production; configure keys in your host secret store.",
        )

    updates: Dict[str, Optional[str]] = {}

    for field_name, val in (
        ("SCRAPINGDOG_API_KEY", body.scrapingdog_api_key),
        ("GEMINI_API_KEY", body.gemini_api_key),
        ("GEMINI_MODEL", body.gemini_model),
    ):
        if val is not None:
            cleaned = val.strip()
            if any(ch in cleaned for ch in ("\r", "\n", "\x00")):
                raise HTTPException(status_code=422, detail=f"{field_name} contains invalid control characters.")
            if cleaned:
                updates[field_name] = cleaned

    if body.clear_scrapingdog_key:
        updates["SCRAPINGDOG_API_KEY"] = ""
    if body.clear_gemini_key:
        updates["GEMINI_API_KEY"] = ""
    if body.scrapingdog_run_credit_budget is not None:
        updates["SCRAPINGDOG_RUN_CREDIT_BUDGET"] = str(body.scrapingdog_run_credit_budget)
    if body.scrapingdog_daily_credit_budget is not None:
        updates["SCRAPINGDOG_DAILY_CREDIT_BUDGET"] = str(body.scrapingdog_daily_credit_budget)

    if updates:
        env_path = _resolve_root_env_path()
        _upsert_env_file(env_path, updates)
        for k, v in updates.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_settings.cache_clear()

    return _serialize_integrations(get_settings())


@router.post("/settings/integrations/test")
async def test_scrapingdog_integration(
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    _ = user
    client = ScrapingdogClient()
    if not client.has_api_key:
        raise HTTPException(status_code=400, detail="SCRAPINGDOG_API_KEY is not configured yet.")
    acct = await client.get_account_info()
    return {
        "ok": acct.get("credits_remaining") is not None or acct.get("request_limit") is not None,
        "account": acct,
    }


def _probe_gemini_sync(api_key: str, model_name: str) -> Dict[str, Any]:
    from google import genai  # type: ignore

    client = genai.Client(api_key=api_key)
    try:
        info = client.models.get(model=model_name)
        return {
            "ok": True,
            "model_available": True,
            "model": getattr(info, "name", None) or model_name,
            "suggested_models": [],
            "note": f"Connected! Gemini API key & model '{model_name}' are ready.",
        }
    except Exception as get_exc:
        # Check whether the key itself works and list accessible models if model name differs.
        try:
            listed = list(client.models.list(config={"page_size": 15}))
            suggestions = [
                str(getattr(m, "name", "")).removeprefix("models/")
                for m in listed
                if "gemini" in str(getattr(m, "name", "")).lower()
            ][:5]
            return {
                "ok": False,
                "model_available": False,
                "model": model_name,
                "suggested_models": suggestions,
                "note": f"API key is valid, but model '{model_name}' was unavailable ({type(get_exc).__name__}). Available models: {', '.join(suggestions) or 'check Google AI Studio'}.",
            }
        except Exception as auth_exc:
            return {
                "ok": False,
                "model_available": False,
                "model": model_name,
                "suggested_models": [],
                "note": f"Gemini authentication failed ({type(auth_exc).__name__}). Verify GEMINI_API_KEY.",
            }


@router.post("/settings/integrations/test-gemini")
async def test_gemini_integration(
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    _ = user
    settings = get_settings()
    key = settings.gemini_api_key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="GEMINI_API_KEY is not configured yet.")
    return await asyncio.to_thread(_probe_gemini_sync, key, settings.gemini_model)

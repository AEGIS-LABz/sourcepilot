"""Supabase PostgREST repository using the buyer JWT, so every request obeys RLS.

The deterministic engines retain the same domain models as the local SQLAlchemy store.
No service-role key or database password is required or used.
"""
import json
import uuid
from types import SimpleNamespace

import httpx
from fastapi import HTTPException

from app.config import get_settings
from app.db.store import ProjectStore
from app.matching.equivalence import evaluate_product_match
from app.schemas import ActionDraftResponse, ActionDraftUpdate, OptimisationResponse


class SupabaseProjectStore(ProjectStore):
    def __init__(self, client: httpx.AsyncClient, user_id: str, access_token: str):
        self.client = client
        self.workspace_id = user_id
        self.access_token = access_token
        self._projects = {}
        settings = get_settings()
        self.base_url = f"{settings.supabase_url.rstrip('/')}/rest/v1"
        self.headers = {"apikey": settings.supabase_publishable_key,
                        "Authorization": f"Bearer {access_token}", "Prefer": "return=representation"}

    async def _request(self, method, path, *, params=None, body=None):
        try:
            response = await self.client.request(method, f"{self.base_url}/{path}",
                headers=self.headers, params=params, json=body)
        except httpx.HTTPError as exc:
            raise HTTPException(503, "Procurement database is unavailable. Your data was not replaced with local data.") from exc
        if response.status_code == 401:
            raise HTTPException(401, "Your database session expired or access was denied. Sign in again.")
        if response.status_code == 403:
            raise HTTPException(403, "Your project role does not allow this action, or access was removed.")
        try:
            error_code = response.json().get("code") if not response.is_success else None
        except (ValueError, AttributeError):
            error_code = None
        if response.status_code == 409 or error_code == "40001":
            raise HTTPException(409, "Project inputs changed while this operation was running. Reload and retry.")
        if not response.is_success:
            raise HTTPException(503, "Unable to save or load procurement data. Try again.")
        return response.json() if response.content else None

    @staticmethod
    def _row(data):
        if not data:
            return None
        values = dict(data)
        values.setdefault("input_revision", "legacy")
        values.setdefault("archived", False)
        values["workspace_id"] = values["owner_id"]
        for field in ("requirements_json", "constraints_json", "clarifications_json", "offers_json",
                      "matches_json", "quotation_json", "telemetry_json"):
            if values.get(field) is not None:
                values[field] = json.dumps(values[field])
        return SimpleNamespace(**values)

    async def get_project(self, project_id):
        if project_id in self._projects:
            return self._projects[project_id]
        try:
            uuid.UUID(project_id)
        except (ValueError, TypeError):
            return None
        rows = await self._request("GET", "sourcepilot_projects", params={
            "id": f"eq.{project_id}", "owner_id": f"eq.{self.workspace_id}", "limit": "1"})
        if not rows:
            rows = await self._request("GET", "sourcepilot_projects", params={"id": f"eq.{project_id}", "limit": "1"})
        row = self._row(rows[0]) if rows else None
        if row is not None:
            self._projects[project_id] = row
        return row

    async def get_project_role(self, project_id):
        row = await self.get_project(project_id)
        if row is None:
            return None
        if getattr(row, "owner_id", getattr(row, "workspace_id", self.workspace_id)) == self.workspace_id:
            return "owner"
        rows = await self._request("GET", "sourcepilot_project_memberships", params={
            "project_id": f"eq.{project_id}", "user_id": f"eq.{self.workspace_id}", "limit": "1"})
        return rows[0]["role"] if rows else None

    async def list_projects(self):
        rows = await self._request("GET", "sourcepilot_projects", params={
            "select": "id,owner_id,title,source_type,status,archived,requirements_json,constraints_json,input_revision,updated_at,latest_run:sourcepilot_optimisation_runs(payload_json),viewer_membership:sourcepilot_project_memberships(role)",
            "order": "updated_at.desc", "limit": "200", "latest_run.order": "created_at.desc", "latest_run.limit": "1",
            "viewer_membership.user_id": f"eq.{self.workspace_id}", "viewer_membership.limit": "1"})
        result = []
        for row in rows:
            nested = row.get("latest_run") or []
            opt = self._current_optimisation(self._row(row), nested[0]["payload_json"]) if nested else None
            rec = next((p for p in opt.plans if p.is_recommended), opt.plans[0] if opt and opt.plans else None) if opt else None
            result.append({"id": row["id"], "title": row["title"], "source_type": row["source_type"],
                "status": row["status"], "item_count": len(row["requirements_json"]),
                "role": "owner" if row["owner_id"] == self.workspace_id else next((m["role"] for m in row.get("viewer_membership", [])), None),
                "archived": row.get("archived", False),
                "budget_paise": row["constraints_json"].get("budget_paise"),
                "best_cost_paise": rec.total_known_cost_paise if rec else None,
                "naive_baseline_paise": opt.naive_baseline_paise if opt else None,
                "supplier_count": rec.supplier_count if rec else None, "updated_at": row["updated_at"]})
        return result

    def _current_optimisation(self, row, payload):
        from app.normalisation.quantities import quantity_snapshot_current
        if not quantity_snapshot_current(json.loads(row.requirements_json), payload):
            return None
        if payload.get("_input_hash") != self._input_hash(row):
            return None
        if payload.get("_input_revision") and payload["_input_revision"] != row.input_revision:
            return None
        return OptimisationResponse.model_validate(payload)

    async def create_project(self, project_id, title, source_type, requirements, constraints,
                             clarifications, status="draft", quotation=None):
        for req in requirements:
            if not req.id:
                req.id = str(uuid.uuid4())
        rows = await self._request("POST", "sourcepilot_projects", body={
            "id": project_id, "owner_id": self.workspace_id, "title": title, "source_type": source_type,
            "requirements_json": [r.model_dump(mode="json") for r in requirements],
            "constraints_json": constraints.model_dump(mode="json"), "clarifications_json": clarifications,
            "status": status, "quotation_json": quotation.model_dump(mode="json") if quotation else None,
        })
        row = self._row(rows[0])
        self._projects[project_id] = row
        return row

    async def update_requirements(self, project_id, requirements, constraints, status="confirmed", expected_revision=None):
        row = await self.get_project(project_id)
        if row is None:
            return None
        await self.require_project_permission(project_id, "write")
        state = self.decode_project_state(row)
        previous = {r.id: r for r in state["requirements"]}
        offers, matches = {}, {}
        for req in requirements:
            if not req.id:
                req.id = str(uuid.uuid4())
            changed = previous.get(req.id) != req
            if changed:
                req.approved_alternative_ids = []
            offers[req.id] = state["offers_by_req"].get(req.id, [])
            for offer in offers[req.id]:
                match = state["matches_by_offer"].get(offer.id)
                matches[offer.id] = evaluate_product_match(req, offer) if changed or not match else match
        values = {
            "p_id": project_id, "p_requirements": [r.model_dump(mode="json") for r in requirements],
            "p_constraints": constraints.model_dump(mode="json"),
            "p_offers": {k: [o.model_dump(mode="json") for o in v] for k, v in offers.items()},
            "p_matches": {k: m.model_dump(mode="json") for k, m in matches.items()}, "p_status": status}
        if expected_revision is not None or getattr(row, "input_revision", None):
            values["p_expected_revision"] = expected_revision or row.input_revision
        await self._request("POST", "rpc/sourcepilot_update_requirements", body=values)
        self._projects.pop(project_id, None)
        return await self.get_project(project_id)

    async def save_research_results(self, project_id, offers_by_req, matches_by_offer, telemetry,
                                    quotation=None, status="researched", expected_revision=None, invalidate_inputs=False):
        values = {"offers_json": {k: [o.model_dump(mode="json") for o in v] for k, v in offers_by_req.items()},
            "matches_json": {k: m.model_dump(mode="json") for k, m in matches_by_offer.items()}, "status": status}
        await self.require_project_permission(project_id, "write")
        if telemetry:
            values["telemetry_json"] = telemetry.model_dump(mode="json")
        if quotation:
            values["quotation_json"] = quotation.model_dump(mode="json")
        if invalidate_inputs:
            values["_invalidate_inputs"] = True
        row = await self.get_project(project_id)
        if row is None:
            raise HTTPException(404, "Project not found")
        await self._request("POST", "rpc/sourcepilot_save_research", body={"p_project_id": project_id,
            "p_expected_revision": expected_revision or row.input_revision, "p_values": values})
        self._projects.pop(project_id, None)

    async def save_optimisation(self, opt, expected_revision=None):
        await self.require_project_permission(opt.project_id, "write")
        row = await self.get_project(opt.project_id)
        if row is None:
            raise HTTPException(404, "Project not found")
        payload = opt.model_dump(mode="json")
        payload["_input_hash"] = self._input_hash(row)
        payload["_input_revision"] = expected_revision or row.input_revision
        await self._request("POST", "rpc/sourcepilot_save_optimisation", body={
            "p_project_id": opt.project_id, "p_payload": payload})

    async def save_research_and_optimisation(self, project_id, offers_by_req, matches_by_offer,
            telemetry, opt, quotation=None, expected_revision=None):
        if opt.project_id != project_id:
            raise HTTPException(422, "Plan project does not match research project")
        await self.require_project_permission(project_id, "write")
        row = await self.get_project(project_id)
        if row is None:
            raise HTTPException(404, "Project not found")
        payload = opt.model_dump(mode="json")
        payload["_input_hash"] = self._input_hash(row)
        payload["_input_revision"] = expected_revision or row.input_revision
        values = {"offers_json": {k: [o.model_dump(mode="json") for o in v] for k, v in offers_by_req.items()},
            "matches_json": {k: m.model_dump(mode="json") for k, m in matches_by_offer.items()}, "status": "optimised"}
        if telemetry:
            values["telemetry_json"] = telemetry.model_dump(mode="json")
        if quotation:
            values["quotation_json"] = quotation.model_dump(mode="json")
        await self._request("POST", "rpc/sourcepilot_save_research_and_optimisation", body={
            "p_project_id": project_id, "p_expected_revision": expected_revision or row.input_revision,
            "p_values": values, "p_payload": payload})
        self._projects.pop(project_id, None)

    async def get_latest_optimisation(self, project_id):
        row = await self.get_project(project_id)
        if row is None:
            return None
        rows = await self._request("GET", "sourcepilot_optimisation_runs", params={
            "project_id": f"eq.{project_id}", "order": "created_at.desc", "limit": "1"})
        if not rows:
            return None
        return self._current_optimisation(row, rows[0]["payload_json"])

    async def list_optimisation_history(self, project_id):
        if not await self.get_project(project_id):
            return []
        rows = await self._request("GET", "sourcepilot_optimisation_runs", params={
            "project_id": f"eq.{project_id}", "order": "created_at.desc", "limit": "50"})
        return [OptimisationResponse.model_validate(row["payload_json"]) for row in rows]

    async def update_project_metadata(self, project_id, title=None, archived=None):
        if not await self.get_project(project_id):
            return None
        await self.require_project_permission(project_id, "write")
        values = {}
        if title is not None:
            if not title.strip() or len(title.strip()) > 300:
                raise HTTPException(422, "Project title must contain 1–300 characters")
            values["title"] = title.strip()
        if archived is not None:
            values["archived"] = bool(archived)
        if values:
            await self._request("PATCH", "sourcepilot_projects", params={"id": f"eq.{project_id}",
                "owner_id": f"eq.{self.workspace_id}"}, body=values)
        self._projects.pop(project_id, None)
        return await self.get_project(project_id)

    async def create_research_run(self, project_id, run_id, expected_revision, idempotency_key=None):
        return await self._request("POST", "rpc/sourcepilot_start_research", body={
            "p_project_id": project_id, "p_run_id": run_id, "p_expected_revision": expected_revision,
            "p_idempotency_key": idempotency_key})

    async def get_research_run(self, run_id):
        try:
            uuid.UUID(run_id)
        except (ValueError, TypeError):
            return None
        rows = await self._request("GET", "sourcepilot_research_runs", params={"id": f"eq.{run_id}", "limit": "1"})
        if not rows:
            return None
        row = rows[0]
        # A dead worker is visible and recoverable; never silently repeat paid work.
        from datetime import datetime, timedelta, timezone
        if row["status"] == "running" and datetime.fromisoformat(row["updated_at"].replace("Z", "+00:00")) < datetime.now(timezone.utc) - timedelta(minutes=10):
            row["status"] = "interrupted"
            row["error"] = "The research worker stopped responding. Review usage before retrying."
        return {**row, "research_run_id": row["id"], "_created": False}

    async def get_active_research_run(self, project_id):
        if not await self.get_project(project_id):
            return None
        rows = await self._request("GET", "sourcepilot_research_runs", params={
            "project_id": f"eq.{project_id}", "order": "created_at.desc", "limit": "1"})
        return await self.get_research_run(rows[0]["id"]) if rows else None

    async def append_research_event(self, run_id, event):
        return await self._request("POST", "rpc/sourcepilot_append_research_event", body={
            "p_run_id": run_id, "p_event": {"event": str(event.get("event", "progress")), "data": event.get("data", {})}})

    async def list_research_events(self, run_id, after_sequence=0):
        if not await self.get_research_run(run_id):
            return []
        rows = await self._request("GET", "sourcepilot_research_events", params={"run_id": f"eq.{run_id}",
            "sequence": f"gt.{after_sequence}", "order": "sequence.asc", "limit": "500"})
        return [{"sequence": row["sequence"], **row["payload_json"]} for row in rows]

    async def finish_research_run(self, run_id, status, error=None):
        if status not in {"completed", "failed", "superseded", "cancelled", "interrupted"}:
            raise ValueError("Invalid terminal research status")
        run = await self.get_research_run(run_id)
        if run is None:
            return None
        role = await self.require_project_permission(run["project_id"], "write")
        if run["owner_id"] != self.workspace_id and role != "owner":
            raise HTTPException(403, "Only the initiating buyer or project owner can update this run")
        await self._request("PATCH", "sourcepilot_research_runs", params={"id": f"eq.{run_id}", "status": "eq.running"},
            body={"status": status, "error": error})

    async def reserve_provider_credits(self, credits, daily_limit):
        if credits < 1 or credits > min(daily_limit, 10000) or not 1 <= daily_limit <= 100000:
            raise HTTPException(429, "The requested credits exceed your daily allowance")
        reservation = await self._request("POST", "rpc/sourcepilot_reserve_provider_credits", body={
            "p_credits": credits, "p_daily_limit": daily_limit})
        if not reservation:
            raise HTTPException(429, "Daily research credit allowance reached. Reservations reset at 00:00 UTC.")
        return reservation

    async def settle_provider_credits(self, reservation, actual_known_credits, outcome):
        await self._request("POST", "rpc/sourcepilot_settle_provider_credits", body={
            "p_reservation": reservation, "p_actual_known_credits": actual_known_credits, "p_outcome": outcome[:32]})

    async def save_rescue(self, project_id, rescue):
        await self.require_project_permission(project_id, "write")
        await self._request("POST", "sourcepilot_rescue_scenarios", body={
            "id": rescue.scenario_id, "project_id": project_id, "payload_json": rescue.model_dump(mode="json")})

    async def save_action_draft(self, project_id, draft):
        await self.require_project_permission(project_id, "write")
        row = await self.get_project(project_id)
        if row is None:
            raise HTTPException(404, "Project not found")
        draft.input_revision = draft.input_revision or row.input_revision
        values = draft.model_dump(mode="json")
        values["project_id"] = project_id
        await self._request("POST", "sourcepilot_action_drafts", body=values)

    async def list_action_drafts(self, project_id):
        rows = await self._request("GET", "sourcepilot_action_drafts", params={
            "project_id": f"eq.{project_id}", "invalidated_at": "is.null", "order": "created_at.desc"})
        return [ActionDraftResponse.model_validate(row) for row in rows]

    async def update_action_draft(self, project_id, draft_id, update: ActionDraftUpdate, approved_by=None):
        if not await self.get_project(project_id):
            return None
        try:
            uuid.UUID(draft_id)
        except ValueError:
            return None
        rows = await self._request("GET", "sourcepilot_action_drafts", params={
            "id": f"eq.{draft_id}", "project_id": f"eq.{project_id}", "invalidated_at": "is.null"})
        if not rows:
            return None
        old = rows[0]
        if update.expected_revision is not None and old.get("revision", 1) != update.expected_revision:
            raise HTTPException(409, "This draft changed in another tab. Reload and review the latest revision.")
        role = await self.require_project_permission(project_id, "draft")
        if role == "approver" and any(getattr(update, key) is not None and getattr(update, key) != old[key]
                for key in ("subject", "body_markdown")):
            raise HTTPException(403, "Approvers review and sign off; buyers edit draft content")
        if update.user_approved is True and role not in {"owner", "approver"}:
            raise HTTPException(403, "An owner or approver must approve this draft")
        values = update.model_dump(exclude_none=True)
        values.pop("expected_revision", None)
        if update.user_approved is True:
            values["approval_request_nonce"] = str(uuid.uuid4())
        if any(values.get(key, old[key]) != old[key] for key in ("subject", "body_markdown")):
            values.setdefault("user_approved", False)
        params = {"id": f"eq.{draft_id}", "project_id": f"eq.{project_id}", "invalidated_at": "is.null"}
        if update.expected_revision is not None:
            params["revision"] = f"eq.{update.expected_revision}"
        rows = await self._request("PATCH", "sourcepilot_action_drafts", params=params, body=values)
        if not rows and update.expected_revision is not None:
            raise HTTPException(409, "This draft changed in another tab. Reload and review the latest revision.")
        return ActionDraftResponse.model_validate(rows[0]) if rows else None

    async def list_activity(self, project_id=None):
        params = {"order": "created_at.desc", "limit": "100"}
        if project_id:
            if not await self.get_project(project_id):
                raise HTTPException(404, "Project not found")
            params["project_id"] = f"eq.{project_id}"
        return await self._request("GET", "sourcepilot_activity", params=params)

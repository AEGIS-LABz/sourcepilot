"""Async SQLAlchemy Persistence Store (PostgreSQL / Supabase & SQLite compatible).

Stores normalised workspace-isolated procurement projects, requirements, offers,
field-level evidence snapshots, optimisation runs, rescue scenarios, action drafts,
and Scrapingdog API telemetry.
"""

import json
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, delete, exists, inspect, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base
from app.db.collaboration_models import ProjectMembershipRow

from app.config import get_settings
from app.schemas import (
    ActionDraftResponse,
    ActionDraftUpdate,
    NormalizedOffer,
    OptimisationResponse,
    ProductMatchResult,
    ProjectConstraints,
    QuotationAuditReport,
    RequirementSpec,
    RescueResponse,
    ScrapingdogTelemetrySummary,
)


class WorkspaceRow(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ProjectRow(Base):
    __tablename__ = "procurement_projects"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(300))
    source_type: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(50), default="draft")
    input_revision: Mapped[str] = mapped_column(String(64), default=lambda: str(uuid.uuid4()))
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    requirements_json: Mapped[str] = mapped_column(Text, default="[]")
    constraints_json: Mapped[str] = mapped_column(Text, default="{}")
    clarifications_json: Mapped[str] = mapped_column(Text, default="[]")
    offers_json: Mapped[str] = mapped_column(Text, default="{}")
    matches_json: Mapped[str] = mapped_column(Text, default="{}")
    quotation_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    telemetry_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OptimisationSnapshotRow(Base):
    __tablename__ = "optimisation_runs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("procurement_projects.id"), index=True)
    solver_status: Mapped[str] = mapped_column(String(50))
    duration_ms: Mapped[int] = mapped_column(Integer)
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RescueScenarioRow(Base):
    __tablename__ = "procurement_scenarios"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("procurement_projects.id"), index=True)
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ActionDraftRow(Base):
    __tablename__ = "action_drafts"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("procurement_projects.id"), index=True)
    draft_type: Mapped[str] = mapped_column(String(50))
    supplier_domain: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    subject: Mapped[str] = mapped_column(String(400))
    body_markdown: Mapped[str] = mapped_column(Text)
    cited_urls_json: Mapped[str] = mapped_column(Text, default="[]")
    user_approved: Mapped[int] = mapped_column(Integer, default=0)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ActionDraftVersionRow(Base):
    __tablename__ = "action_draft_versions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("procurement_projects.id"), index=True)
    draft_id: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ResearchRunRow(Base):
    __tablename__ = "research_runs"
    __table_args__ = (UniqueConstraint("project_id", "idempotency_key"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("procurement_projects.id"), index=True)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    input_revision: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="running")
    last_sequence: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ResearchEventRow(Base):
    __tablename__ = "research_events"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), ForeignKey("research_runs.id"), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ProviderQuotaRow(Base):
    __tablename__ = "provider_daily_quotas"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    day: Mapped[str] = mapped_column(String(10))
    reserved_credits: Mapped[int] = mapped_column(Integer, default=0)


class ProviderReservationRow(Base):
    __tablename__ = "provider_credit_reservations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    day: Mapped[str] = mapped_column(String(10))
    reserved_credits: Mapped[int] = mapped_column(Integer)
    actual_known_credits: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str] = mapped_column(String(32), default="reserved")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


_engine = None
_session_factory: Optional[async_sessionmaker[AsyncSession]] = None


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _engine, _session_factory
    if _session_factory is None:
        settings = get_settings()
        _engine = create_async_engine(settings.database_url, echo=False, future=True)
        _session_factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _session_factory


async def init_db() -> None:
    get_session_factory()
    assert _engine is not None
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Local SQLite development databases predate revisions. Hosted schema upgrades
        # use the reviewed Supabase migration instead of implicit production DDL.
        if conn.dialect.name == "sqlite":
            columns = await conn.run_sync(lambda c: {x["name"] for x in inspect(c).get_columns("procurement_projects")})
            if "input_revision" not in columns:
                await conn.execute(text("ALTER TABLE procurement_projects ADD COLUMN input_revision VARCHAR(64) NOT NULL DEFAULT 'legacy'"))
            if "archived" not in columns:
                await conn.execute(text("ALTER TABLE procurement_projects ADD COLUMN archived BOOLEAN NOT NULL DEFAULT 0"))
            draft_columns = await conn.run_sync(lambda c: {x["name"] for x in inspect(c).get_columns("action_drafts")})
            if "metadata_json" not in draft_columns:
                await conn.execute(text("ALTER TABLE action_drafts ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'"))

    # Ensure default guest workspace exists
    async with _session_factory() as session:  # type: ignore[misc]
        res = await session.execute(select(WorkspaceRow).where(WorkspaceRow.id == "default"))
        if not res.scalar_one_or_none():
            session.add(
                WorkspaceRow(
                    id="default",
                    name="Default Procurement Workspace",
                    created_at=datetime.now(timezone.utc),
                )
            )
            await session.commit()


class ProjectStore:
    """Repository facade for project state & immutable snapshots."""

    def __init__(self, session: AsyncSession, workspace_id: str = "default") -> None:
        self.session = session
        self.workspace_id = workspace_id

    @staticmethod
    def _input_hash(row: ProjectRow) -> str:
        payload = {"requirements": json.loads(row.requirements_json), "constraints": json.loads(row.constraints_json)}
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def _access_clause(self, roles=None):
        member = select(ProjectMembershipRow.id).where(ProjectMembershipRow.project_id == ProjectRow.id,
            ProjectMembershipRow.user_id == self.workspace_id, ProjectMembershipRow.owner_id == ProjectRow.workspace_id)
        if roles is not None:
            member = member.where(ProjectMembershipRow.role.in_(roles))
        return or_(ProjectRow.workspace_id == self.workspace_id, exists(member))

    async def get_project_role(self, project_id):
        owner = (await self.session.execute(select(ProjectRow.workspace_id).where(ProjectRow.id == project_id))).scalar_one_or_none()
        if owner is None:
            return None
        if owner == self.workspace_id:
            return "owner"
        return (await self.session.execute(select(ProjectMembershipRow.role).where(
            ProjectMembershipRow.project_id == project_id, ProjectMembershipRow.user_id == self.workspace_id,
            ProjectMembershipRow.owner_id == owner))).scalar_one_or_none()

    async def require_project_permission(self, project_id, permission="read"):
        role = await self.get_project_role(project_id)
        allowed = {"read": {"owner", "buyer", "reviewer", "approver"}, "write": {"owner", "buyer"},
            "approve": {"owner", "approver"}, "draft": {"owner", "buyer", "approver"}, "manage": {"owner"}}
        if role is None:
            raise HTTPException(404, "Project not found")
        if role not in allowed[permission]:
            raise HTTPException(403, f"Your {role} role cannot perform this action")
        return role

    async def list_projects(self) -> List[Dict[str, Any]]:
        stmt = (
            select(ProjectRow)
            .where(self._access_clause())
            .order_by(ProjectRow.updated_at.desc())
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        summaries = []
        for r in rows:
            reqs = json.loads(r.requirements_json)
            constraints = json.loads(r.constraints_json)
            latest_opt = await self.get_latest_optimisation(r.id)
            best_cost = None
            naive_cost = None
            sup_count = None
            if latest_opt and latest_opt.plans:
                rec = next((p for p in latest_opt.plans if p.is_recommended), latest_opt.plans[0])
                best_cost = rec.total_known_cost_paise
                sup_count = rec.supplier_count
                naive_cost = latest_opt.naive_baseline_paise
            summaries.append(
                {
                    "id": r.id,
                    "title": r.title,
                    "source_type": r.source_type,
                    "status": r.status,
                    "role": await self.get_project_role(r.id),
                    "archived": r.archived,
                    "item_count": len(reqs),
                    "budget_paise": constraints.get("budget_paise"),
                    "best_cost_paise": best_cost,
                    "naive_baseline_paise": naive_cost,
                    "supplier_count": sup_count,
                    "updated_at": r.updated_at.isoformat(),
                }
            )
        return summaries

    async def create_project(
        self,
        project_id: str,
        title: str,
        source_type: str,
        requirements: List[RequirementSpec],
        constraints: ProjectConstraints,
        clarifications: List[str],
        status: str = "draft",
        quotation: Optional[QuotationAuditReport] = None,
    ) -> ProjectRow:
        now = datetime.now(timezone.utc)
        for req in requirements:
            if not req.id:
                req.id = str(uuid.uuid4())
        row = ProjectRow(
            id=project_id,
            workspace_id=self.workspace_id,
            title=title,
            source_type=source_type,
            status=status,
            requirements_json=json.dumps([r.model_dump(mode="json") for r in requirements]),
            constraints_json=constraints.model_dump_json(),
            clarifications_json=json.dumps(clarifications),
            offers_json="{}",
            matches_json="{}",
            quotation_json=quotation.model_dump_json() if quotation else None,
            telemetry_json=None,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        await self.session.commit()
        return row

    async def get_project(self, project_id: str) -> Optional[ProjectRow]:
        stmt = select(ProjectRow).where(
            ProjectRow.id == project_id, self._access_clause()
        )
        return (await self.session.execute(stmt.execution_options(populate_existing=True))).scalar_one_or_none()

    async def _guard_project_revision(self, project_id: str, expected_revision: Optional[str] = None, permission="write") -> ProjectRow:
        await self.require_project_permission(project_id, permission)
        allowed = {"write": ["buyer"], "approve": ["approver"], "draft": ["buyer", "approver"]}
        statement = update(ProjectRow).where(ProjectRow.id == project_id, self._access_clause(allowed[permission]))
        if expected_revision is not None:
            statement = statement.where(ProjectRow.input_revision == expected_revision)
        row = (await self.session.execute(statement.values(input_revision=ProjectRow.input_revision)
            .returning(ProjectRow).execution_options(populate_existing=True))).scalar_one_or_none()
        if row is None:
            await self.session.rollback()
            raise HTTPException(409, "Project inputs changed while this operation was running. Reload and retry; old results were not promoted.")
        return row

    async def update_requirements(
        self,
        project_id: str,
        requirements: List[RequirementSpec],
        constraints: ProjectConstraints,
        status: str = "confirmed",
        expected_revision: Optional[str] = None,
    ) -> Optional[ProjectRow]:
        if not await self.get_project(project_id):
            return None
        row = await self._guard_project_revision(project_id, expected_revision)
        for req in requirements:
            if not req.id:
                req.id = str(uuid.uuid4())
        changed = (
            json.loads(row.requirements_json) != [r.model_dump(mode="json") for r in requirements]
            or json.loads(row.constraints_json) != constraints.model_dump(mode="json")
        )
        if changed:
            row.input_revision = str(uuid.uuid4())
            # Retain source snapshots, but rerun identity gates after buyer edits.
            from app.matching.equivalence import evaluate_product_match

            old_state = self.decode_project_state(row)
            old_reqs = {r.id: r for r in old_state["requirements"]}
            offers = {r.id: old_state["offers_by_req"].get(r.id, []) for r in requirements}
            matches = {}
            for req in requirements:
                for off in offers[req.id]:
                    previous = old_state["matches_by_offer"].get(off.id)
                    matches[off.id] = (
                        previous if old_reqs.get(req.id) == req and previous
                        else evaluate_product_match(req, off)
                    )
            row.offers_json = json.dumps({k: [o.model_dump(mode="json") for o in v] for k, v in offers.items()})
            row.matches_json = json.dumps({k: m.model_dump(mode="json") for k, m in matches.items()})
            # Derived plans and approvals no longer represent the edited request.
            await self.session.execute(delete(ActionDraftRow).where(ActionDraftRow.project_id == project_id))
        row.requirements_json = json.dumps([r.model_dump(mode="json") for r in requirements])
        row.constraints_json = constraints.model_dump_json()
        row.status = status
        row.updated_at = datetime.now(timezone.utc)
        await self.session.commit()
        return row

    async def save_research_results(
        self,
        project_id: str,
        offers_by_req: Dict[str, List[NormalizedOffer]],
        matches_by_offer: Dict[str, ProductMatchResult],
        telemetry: Optional[ScrapingdogTelemetrySummary],
        quotation: Optional[QuotationAuditReport] = None,
        status: str = "researched",
        expected_revision: Optional[str] = None,
        invalidate_inputs: bool = False,
    ) -> None:
        row = await self._guard_project_revision(project_id, expected_revision)
        previous_revision = row.input_revision
        self._apply_research(row, offers_by_req, matches_by_offer, telemetry, quotation, status, invalidate_inputs)
        if row.input_revision != previous_revision:
            await self.session.execute(delete(ActionDraftRow).where(ActionDraftRow.project_id == project_id))
        await self.session.commit()

    @staticmethod
    def _apply_research(row, offers_by_req, matches_by_offer, telemetry, quotation, status, invalidate_inputs=False):
        offers_json = json.dumps(
            {k: [o.model_dump(mode="json") for o in v] for k, v in offers_by_req.items()}
        )
        matches_json = json.dumps(
            {k: v.model_dump(mode="json") for k, v in matches_by_offer.items()}
        )
        if invalidate_inputs or json.loads(row.offers_json) != json.loads(offers_json) or json.loads(row.matches_json) != json.loads(matches_json):
            row.input_revision = str(uuid.uuid4())
        row.offers_json, row.matches_json = offers_json, matches_json
        if telemetry:
            row.telemetry_json = telemetry.model_dump_json()
        if quotation:
            row.quotation_json = quotation.model_dump_json()
        row.status = status
        row.updated_at = datetime.now(timezone.utc)

    def _add_optimisation(self, row, opt):
        payload = opt.model_dump(mode="json")
        payload["_input_hash"] = self._input_hash(row)
        payload["_input_revision"] = row.input_revision
        snap = OptimisationSnapshotRow(
            id=opt.optimisation_run_id,
            project_id=opt.project_id,
            solver_status=opt.solver_status,
            duration_ms=opt.duration_ms,
            payload_json=json.dumps(payload),
            created_at=datetime.now(timezone.utc),
        )
        self.session.add(snap)
        row.status = "optimised" if opt.solver_status in {"optimal", "feasible"} else opt.solver_status
        row.updated_at = datetime.now(timezone.utc)

    async def save_optimisation(self, opt: OptimisationResponse, expected_revision: Optional[str] = None) -> None:
        row = await self._guard_project_revision(opt.project_id, expected_revision)
        self._add_optimisation(row, opt)
        await self.session.commit()

    async def save_research_and_optimisation(self, project_id, offers_by_req, matches_by_offer,
            telemetry, opt, quotation=None, expected_revision=None):
        if opt.project_id != project_id:
            raise HTTPException(422, "Plan project does not match research project")
        row = await self._guard_project_revision(project_id, expected_revision)
        previous_revision = row.input_revision
        self._apply_research(row, offers_by_req, matches_by_offer, telemetry, quotation, "optimised")
        if row.input_revision != previous_revision:
            await self.session.execute(delete(ActionDraftRow).where(ActionDraftRow.project_id == project_id))
        self._add_optimisation(row, opt)
        await self.session.commit()

    async def get_latest_optimisation(self, project_id: str) -> Optional[OptimisationResponse]:
        row = await self.get_project(project_id)
        if row is None:
            return None
        stmt = (
            select(OptimisationSnapshotRow)
            .where(OptimisationSnapshotRow.project_id == project_id)
            .order_by(OptimisationSnapshotRow.created_at.desc())
            .limit(1)
        )
        snap = (await self.session.execute(stmt)).scalar_one_or_none()
        if not snap:
            return None
        saved_hash = json.loads(snap.payload_json).get("_input_hash")
        saved_revision = json.loads(snap.payload_json).get("_input_revision")
        if saved_revision and saved_revision != row.input_revision:
            return None
        if saved_hash and saved_hash != self._input_hash(row):
            return None
        if not saved_hash and row.status in {"draft", "confirmed"}:
            return None
        from app.normalisation.quantities import quantity_snapshot_current
        if not quantity_snapshot_current(json.loads(row.requirements_json), json.loads(snap.payload_json)):
            return None
        return OptimisationResponse.model_validate_json(snap.payload_json)

    async def list_optimisation_history(self, project_id):
        if not await self.get_project(project_id):
            return []
        rows = (await self.session.execute(select(OptimisationSnapshotRow).where(
            OptimisationSnapshotRow.project_id == project_id).order_by(
            OptimisationSnapshotRow.created_at.desc()).limit(50))).scalars().all()
        return [OptimisationResponse.model_validate_json(row.payload_json) for row in rows]

    async def update_project_metadata(self, project_id, title=None, archived=None):
        row = await self.get_project(project_id)
        if row is None:
            return None
        await self.require_project_permission(project_id, "write")
        if title is not None:
            if not title.strip() or len(title.strip()) > 300:
                raise HTTPException(422, "Project title must contain 1–300 characters")
            row.title = title.strip()
        if archived is not None:
            row.archived = bool(archived)
        row.updated_at = datetime.now(timezone.utc)
        await self.session.commit()
        return row

    @staticmethod
    def _research_dict(row, created=False):
        return {"id": row.id, "research_run_id": row.id, "project_id": row.project_id,
            "input_revision": row.input_revision, "status": row.status, "owner_id": row.workspace_id,
            "last_sequence": row.last_sequence, "error": row.error,
            "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat(),
            "_created": created}

    async def create_research_run(self, project_id, run_id, expected_revision, idempotency_key=None):
        await self._guard_project_revision(project_id, expected_revision)
        if idempotency_key:
            old = (await self.session.execute(select(ResearchRunRow).where(
                ResearchRunRow.project_id == project_id, ResearchRunRow.idempotency_key == idempotency_key))).scalar_one_or_none()
            if old:
                await self.session.commit()
                return self._research_dict(old)
        active = (await self.session.execute(select(ResearchRunRow).where(
            ResearchRunRow.project_id == project_id, ResearchRunRow.status == "running"))).scalars().all()
        now = datetime.now(timezone.utc)
        for old in active:
            recent = old.updated_at.replace(tzinfo=timezone.utc) > now - timedelta(minutes=10)
            if old.input_revision == expected_revision and recent:
                await self.session.commit()
                return self._research_dict(old)
            old.status = "interrupted" if old.input_revision == expected_revision else "superseded"
            old.error = "The research worker stopped responding." if old.status == "interrupted" else "Project inputs changed."
            old.updated_at = now
        row = ResearchRunRow(id=run_id, project_id=project_id, workspace_id=self.workspace_id,
            input_revision=expected_revision, idempotency_key=idempotency_key, status="running",
            last_sequence=0, created_at=now, updated_at=now)
        self.session.add(row)
        await self.session.commit()
        return self._research_dict(row, created=True)

    async def get_research_run(self, run_id):
        row = (await self.session.execute(select(ResearchRunRow).where(
            ResearchRunRow.id == run_id)
            .execution_options(populate_existing=True))).scalar_one_or_none()
        if row is None or not await self.get_project(row.project_id):
            return None
        result = self._research_dict(row)
        if row.status == "running" and row.updated_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc) - timedelta(minutes=10):
            result["status"] = "interrupted"
            result["error"] = "The research worker stopped responding. Review usage before retrying."
        return result

    async def get_active_research_run(self, project_id):
        if not await self.get_project(project_id):
            return None
        row = (await self.session.execute(select(ResearchRunRow).where(
            ResearchRunRow.project_id == project_id)
            .order_by(ResearchRunRow.created_at.desc()).limit(1))).scalar_one_or_none()
        return await self.get_research_run(row.id) if row else None

    async def append_research_event(self, run_id, event):
        run = await self.get_research_run(run_id)
        if run is None:
            raise HTTPException(404, "Research run not found")
        role = await self.require_project_permission(run["project_id"], "write")
        if run["owner_id"] != self.workspace_id and role != "owner":
            raise HTTPException(403, "Only the initiating buyer or project owner can update this run")
        row = (await self.session.execute(update(ResearchRunRow).where(
            ResearchRunRow.id == run_id,
            ResearchRunRow.status == "running").values(last_sequence=ResearchRunRow.last_sequence + 1,
            updated_at=datetime.now(timezone.utc)).returning(ResearchRunRow)
            .execution_options(populate_existing=True))).scalar_one_or_none()
        if row is None:
            await self.session.rollback()
            raise HTTPException(409, "Research run is unavailable or no longer running")
        payload = {"event": str(event.get("event", "progress")), "data": event.get("data", {})}
        self.session.add(ResearchEventRow(id=f"{run_id}:{row.last_sequence}", run_id=run_id,
            sequence=row.last_sequence, payload_json=json.dumps(payload), created_at=datetime.now(timezone.utc)))
        await self.session.commit()
        return {"sequence": row.last_sequence, **payload}

    async def list_research_events(self, run_id, after_sequence=0):
        if not await self.get_research_run(run_id):
            return []
        rows = (await self.session.execute(select(ResearchEventRow).where(
            ResearchEventRow.run_id == run_id, ResearchEventRow.sequence > after_sequence)
            .order_by(ResearchEventRow.sequence).limit(500))).scalars().all()
        return [{"sequence": row.sequence, **json.loads(row.payload_json)} for row in rows]

    async def finish_research_run(self, run_id, status, error=None):
        if status not in {"completed", "failed", "superseded", "cancelled", "interrupted"}:
            raise ValueError("Invalid terminal research status")
        run = await self.get_research_run(run_id)
        if run is None:
            return None
        role = await self.require_project_permission(run["project_id"], "write")
        if run["owner_id"] != self.workspace_id and role != "owner":
            raise HTTPException(403, "Only the initiating buyer or project owner can update this run")
        await self.session.execute(update(ResearchRunRow).where(ResearchRunRow.id == run_id,
            ResearchRunRow.status == "running")
            .values(status=status, error=error, updated_at=datetime.now(timezone.utc)))
        await self.session.commit()

    async def reserve_provider_credits(self, credits, daily_limit):
        if credits < 1 or credits > min(daily_limit, 10000) or not 1 <= daily_limit <= 100000:
            raise HTTPException(429, "The requested credits exceed your daily allowance")
        day = datetime.now(timezone.utc).date().isoformat()
        quota_id = f"{self.workspace_id}:{day}"
        await self.session.execute(text("INSERT INTO provider_daily_quotas (id, workspace_id, day, reserved_credits) "
            "VALUES (:id, :owner, :day, 0) ON CONFLICT (id) DO NOTHING"),
            {"id": quota_id, "owner": self.workspace_id, "day": day})
        accepted = (await self.session.execute(update(ProviderQuotaRow).where(
            ProviderQuotaRow.id == quota_id, ProviderQuotaRow.reserved_credits + credits <= daily_limit)
            .values(reserved_credits=ProviderQuotaRow.reserved_credits + credits).returning(ProviderQuotaRow.id))).scalar_one_or_none()
        if accepted is None:
            await self.session.rollback()
            raise HTTPException(429, "Daily research credit allowance reached. Reservations reset at 00:00 UTC.")
        reservation_id = str(uuid.uuid4())
        self.session.add(ProviderReservationRow(id=reservation_id, workspace_id=self.workspace_id, day=day,
            reserved_credits=credits, outcome="reserved", created_at=datetime.now(timezone.utc)))
        await self.session.commit()
        return reservation_id

    async def settle_provider_credits(self, reservation, actual_known_credits, outcome):
        if actual_known_credits is not None and actual_known_credits < 0:
            raise ValueError("Known credits cannot be negative")
        await self.session.execute(update(ProviderReservationRow).where(ProviderReservationRow.id == reservation,
            ProviderReservationRow.workspace_id == self.workspace_id, ProviderReservationRow.outcome == "reserved")
            .values(actual_known_credits=actual_known_credits, outcome=outcome[:32]))
        # No refund: failure/cancellation may have incurred provider charges.
        await self.session.commit()

    async def save_rescue(self, project_id: str, rescue: RescueResponse) -> None:
        self.session.add(
            RescueScenarioRow(
                id=rescue.scenario_id,
                project_id=project_id,
                payload_json=rescue.model_dump_json(),
                created_at=datetime.now(timezone.utc),
            )
        )
        await self.session.commit()

    async def save_action_draft(self, project_id: str, draft: ActionDraftResponse) -> None:
        project = await self.get_project(project_id)
        if project is None:
            raise HTTPException(404, "Project not found")
        project = await self._guard_project_revision(project_id, draft.input_revision or project.input_revision)
        if draft.input_revision is None:
            draft.input_revision = project.input_revision
        if draft.input_revision != project.input_revision:
            raise HTTPException(409, "Project inputs changed. Generate a new action draft.")
        metadata = {key: getattr(draft, key) for key in ("plan_id", "input_revision", "approved_by", "approved_at", "revision")}
        self.session.add(
            ActionDraftRow(
                id=draft.id,
                project_id=project_id,
                draft_type=draft.draft_type,
                supplier_domain=draft.supplier_domain,
                subject=draft.subject,
                body_markdown=draft.body_markdown,
                cited_urls_json=json.dumps(draft.cited_urls),
                user_approved=1 if draft.user_approved else 0,
                metadata_json=json.dumps(metadata),
                created_at=datetime.now(timezone.utc),
            )
        )
        self._record_draft_version(project_id, draft)
        await self.session.commit()

    def _record_draft_version(self, project_id, draft):
        self.session.add(ActionDraftVersionRow(id=str(uuid.uuid4()), project_id=project_id, draft_id=draft.id,
            payload_json=draft.model_dump_json(), created_at=datetime.now(timezone.utc)))

    @staticmethod
    def _draft_response(row):
        return ActionDraftResponse(id=row.id, draft_type=row.draft_type, supplier_domain=row.supplier_domain,
            subject=row.subject, body_markdown=row.body_markdown, cited_urls=json.loads(row.cited_urls_json),
            user_approved=bool(row.user_approved), **json.loads(row.metadata_json))

    async def list_action_drafts(self, project_id: str) -> List[ActionDraftResponse]:
        if not await self.get_project(project_id):
            return []
        stmt = (
            select(ActionDraftRow)
            .where(ActionDraftRow.project_id == project_id)
            .order_by(ActionDraftRow.created_at.desc())
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        return [self._draft_response(row) for row in rows]

    async def update_action_draft(
        self, project_id: str, draft_id: str, update: ActionDraftUpdate, approved_by=None
    ) -> Optional[ActionDraftResponse]:
        project = await self.get_project(project_id)
        if not project:
            return None
        role = await self.require_project_permission(project_id, "draft")
        project = await self._guard_project_revision(project_id, project.input_revision, permission="draft")
        row = (await self.session.execute(select(ActionDraftRow).where(
            ActionDraftRow.id == draft_id, ActionDraftRow.project_id == project_id
        ))).scalar_one_or_none()
        if row is None:
            return None
        if update.expected_revision is not None and json.loads(row.metadata_json).get("revision", 1) != update.expected_revision:
            await self.session.rollback()
            raise HTTPException(409, "This draft changed in another tab. Reload and review the latest revision.")
        content_changed = any(getattr(update, field) is not None and getattr(update, field) != getattr(row, field)
            for field in ("subject", "body_markdown"))
        if content_changed and role not in {"owner", "buyer"}:
            raise HTTPException(403, "Approvers can review and sign off; buyers edit draft content")
        if update.user_approved is True and role not in {"owner", "approver"}:
            raise HTTPException(403, "An owner or approver must approve this draft")
        changed = False
        for field in ("subject", "body_markdown"):
            value = getattr(update, field)
            if value is not None and value != getattr(row, field):
                setattr(row, field, value)
                changed = True
        if changed:
            row.user_approved = 0
        metadata = json.loads(row.metadata_json)
        if changed:
            metadata["revision"] = metadata.get("revision", 1) + 1
        if update.user_approved is not None:
            if update.user_approved and metadata.get("input_revision") not in {None, project.input_revision}:
                raise HTTPException(409, "This draft belongs to older project inputs. Generate a new draft before approval.")
            row.user_approved = int(update.user_approved)
        metadata["approved_by"] = (approved_by or self.workspace_id) if row.user_approved else None
        metadata["approved_at"] = datetime.now(timezone.utc).isoformat() if row.user_approved else None
        row.metadata_json = json.dumps(metadata)
        draft = self._draft_response(row)
        self._record_draft_version(project_id, draft)
        await self.session.commit()
        return draft

    def decode_project_state(
        self, row: ProjectRow
    ) -> Dict[str, Any]:
        reqs = [RequirementSpec.model_validate(x) for x in json.loads(row.requirements_json)]
        constraints = ProjectConstraints.model_validate_json(row.constraints_json)
        clarifications = json.loads(row.clarifications_json)
        raw_offers = json.loads(row.offers_json)
        offers_by_req = {
            k: [NormalizedOffer.model_validate(o) for o in v] for k, v in raw_offers.items()
        }
        raw_matches = json.loads(row.matches_json)
        matches_by_offer = {
            k: ProductMatchResult.model_validate(m) for k, m in raw_matches.items()
        }
        from app.normalisation.quantities import prepare_quantity_inputs
        offers_by_req, matches_by_offer = prepare_quantity_inputs(reqs, offers_by_req, matches_by_offer)
        quotation = (
            QuotationAuditReport.model_validate_json(row.quotation_json)
            if row.quotation_json
            else None
        )
        telemetry = (
            ScrapingdogTelemetrySummary.model_validate_json(row.telemetry_json)
            if row.telemetry_json
            else None
        )
        return {
            "id": row.id,
            "title": row.title,
            "source_type": row.source_type,
            "status": row.status,
            "input_revision": getattr(row, "input_revision", "legacy"),
            "archived": getattr(row, "archived", False),
            "requirements": reqs,
            "constraints": constraints,
            "clarifications": clarifications,
            "offers_by_req": offers_by_req,
            "matches_by_offer": matches_by_offer,
            "quotation": quotation,
            "telemetry": telemetry,
        }

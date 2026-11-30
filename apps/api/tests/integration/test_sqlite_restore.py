"""Exercise an actual SQLite backup and restore with procurement approval history."""
import sqlite3
import tempfile
import uuid
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.store import ActionDraftVersionRow, Base, ProjectStore
from app.fixtures.demo_data import build_demo_dataset
from app.optimiser.solver import optimise_procurement
from app.schemas import ActionDraftResponse, ActionDraftUpdate


@pytest.mark.asyncio
async def test_sqlite_backup_restore_preserves_plan_money_revisions_and_approved_history():
    directory = Path(tempfile.mkdtemp(prefix="sourcepilot-restore-"))
    source_file, backup_file = directory / 'source.db', directory / 'restored.db'
    source_engine = create_async_engine(f'sqlite+aiosqlite:///{source_file}')
    restored_engine = None
    try:
        async with source_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(source_engine, expire_on_commit=False)
        reqs, constraints, offers, matches = build_demo_dataset()
        async with factory() as session:
            store = ProjectStore(session)
            row = await store.create_project('backup-project', 'Restore proof', 'demo', reqs, constraints, [])
            opt = optimise_procurement(row.id, reqs, offers, matches, constraints)
            await store.save_research_and_optimisation(row.id, offers, matches, None, opt, expected_revision=row.input_revision)
            revision = (await store.get_project(row.id)).input_revision
            plan = next((p for p in opt.plans if p.is_recommended), opt.plans[0])
            draft = ActionDraftResponse(id='backup-draft', draft_type='rfq', subject='Confirm the selected basket',
                body_markdown='Please confirm stock and shipping before ordering.', plan_id=plan.id, input_revision=revision)
            await store.save_action_draft(row.id, draft)
            approved = await store.update_action_draft(row.id, draft.id,
                ActionDraftUpdate(user_approved=True, expected_revision=1))
            assert approved.user_approved and approved.approved_at
        await source_engine.dispose()

        # Open the source read-only; sqlite3.backup copies a consistent database,
        # including schema and immutable snapshots, to a separate writable file.
        with closing(sqlite3.connect(f'file:{source_file.as_posix()}?mode=ro', uri=True)) as source:
            with closing(sqlite3.connect(backup_file)) as target:
                source.backup(target)

        restored_engine = create_async_engine(f'sqlite+aiosqlite:///{backup_file}')
        restored_factory = async_sessionmaker(restored_engine, expire_on_commit=False)
        async with restored_factory() as session:
            restored = ProjectStore(session)
            row = await restored.get_project('backup-project')
            saved_plan = await restored.get_latest_optimisation(row.id)
            assert row.input_revision == revision
            assert saved_plan.model_dump() == opt.model_dump()
            assert sum(line.line_subtotal_paise for line in saved_plan.plans[0].line_items) == saved_plan.plans[0].total_items_cost_paise
            assert (await restored.list_action_drafts(row.id))[0].model_dump() == approved.model_dump()
            versions = (await session.execute(select(ActionDraftVersionRow).where(
                ActionDraftVersionRow.project_id == row.id))).scalars().all()
            assert len(versions) == 2 and any('"user_approved":true' in v.payload_json for v in versions)
            state = restored.decode_project_state(row)
            state['requirements'][0].quantity += 1
            await restored.update_requirements(row.id, state['requirements'], state['constraints'], expected_revision=revision)
            assert await restored.get_latest_optimisation(row.id) is None
        async with factory() as session:
            original = ProjectStore(session)
            assert (await original.get_project('backup-project')).input_revision == revision
            assert (await original.get_latest_optimisation('backup-project')).optimisation_run_id == opt.optimisation_run_id
            assert (await original.list_action_drafts('backup-project'))[0].user_approved
    finally:
        await source_engine.dispose()
        if restored_engine is not None:
            await restored_engine.dispose()
        for target in (source_file, backup_file):
            target.unlink(missing_ok=True)
        directory.rmdir()

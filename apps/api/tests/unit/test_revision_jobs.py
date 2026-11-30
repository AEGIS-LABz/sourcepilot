import asyncio
import tempfile
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.store import ActionDraftVersionRow, Base, ProjectStore
from app.fixtures.demo_data import build_demo_dataset
from app.optimiser.solver import optimise_procurement
from app.schemas import ActionDraftResponse, ActionDraftUpdate
from sqlalchemy import select


@pytest.fixture
async def database():
    directory = Path(tempfile.mkdtemp(prefix="sourcepilot-rev-"))
    target = directory / 'jobs.db'
    engine = create_async_engine(f"sqlite+aiosqlite:///{target}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        store = ProjectStore(session)
        reqs, constraints, offers, matches = build_demo_dataset()
        await store.create_project('test-project', 'Procurement', 'demo', reqs, constraints, [])
    yield factory
    await engine.dispose()
    target.unlink()
    directory.rmdir()


@pytest.mark.asyncio
async def test_late_research_cannot_be_promoted_after_requirement_edit(database):
    reqs, constraints, offers, matches = build_demo_dataset()
    async with database() as session:
        store = ProjectStore(session)
        row = await store.get_project('test-project')
        revision = row.input_revision
        state = store.decode_project_state(row)
        opt = optimise_procurement(row.id, state['requirements'], offers, matches, constraints)
    async with database() as session:
        store = ProjectStore(session)
        state['requirements'][0].quantity += 7
        await store.update_requirements('test-project', state['requirements'], constraints)
    async with database() as session:
        store = ProjectStore(session)
        with pytest.raises(HTTPException) as error:
            await store.save_research_and_optimisation('test-project', offers, matches, None, opt,
                expected_revision=revision)
        assert error.value.status_code == 409
        assert await store.get_latest_optimisation('test-project') is None
        assert not any(store.decode_project_state(await store.get_project('test-project'))['offers_by_req'].values())


@pytest.mark.asyncio
async def test_revision_changes_for_input_edit_but_not_identical_save(database):
    async with database() as session:
        store = ProjectStore(session)
        row = await store.get_project('test-project')
        revision = row.input_revision
        state = store.decode_project_state(row)
        row = await store.update_requirements(row.id, state['requirements'], state['constraints'])
        assert row.input_revision == revision
        state['requirements'][0].quantity += 1
        row = await store.update_requirements(row.id, state['requirements'], state['constraints'])
        assert row.input_revision != revision


@pytest.mark.asyncio
async def test_research_events_resume_across_stores_and_remain_owner_scoped(database):
    run_id = str(uuid.uuid4())
    async with database() as session:
        store = ProjectStore(session)
        revision = (await store.get_project('test-project')).input_revision
        created = await store.create_research_run('test-project', run_id, revision, 'retry-key')
        assert created['_created']
        await store.append_research_event(run_id, {'event': 'started', 'data': {'items': 10}})
    async with database() as session:
        store = ProjectStore(session)
        repeated = await store.create_research_run('test-project', str(uuid.uuid4()), revision, 'retry-key')
        assert repeated['id'] == run_id and not repeated['_created']
        await store.append_research_event(run_id, {'event': 'progress', 'data': {'items': 2}})
        events = await store.list_research_events(run_id, after_sequence=1)
        assert len(events) == 1 and events[0]['sequence'] == 2
        assert events[0]['event'] == 'progress'
        await store.finish_research_run(run_id, 'completed')
    async with database() as session:
        assert (await ProjectStore(session).get_research_run(run_id))['status'] == 'completed'
        other = ProjectStore(session, workspace_id='other-buyer')
        assert await other.get_research_run(run_id) is None
        assert await other.list_research_events(run_id) == []
        with pytest.raises(HTTPException):
            await other.append_research_event(run_id, {'event': 'forged', 'data': {}})


@pytest.mark.asyncio
async def test_concurrent_daily_credit_reservations_never_exceed_limit(database):
    async def reserve():
        async with database() as session:
            try:
                return await ProjectStore(session).reserve_provider_credits(5, 5)
            except HTTPException as error:
                assert error.status_code == 429
                return None
    reservations = await asyncio.gather(reserve(), reserve())
    assert sum(r is not None for r in reservations) == 1
    async with database() as session:
        store = ProjectStore(session)
        await store.settle_provider_credits(next(r for r in reservations if r), 0, 'uncertain')
        with pytest.raises(HTTPException) as error:
            await store.reserve_provider_credits(1, 5)
        assert error.value.status_code == 429


@pytest.mark.asyncio
async def test_atomic_research_stamps_new_revision_and_rejects_old_solves(database):
    reqs, constraints, offers, matches = build_demo_dataset()
    async with database() as session:
        store = ProjectStore(session)
        before = (await store.get_project('test-project')).input_revision
        opt = optimise_procurement('test-project', reqs, offers, matches, constraints)
        await store.save_research_and_optimisation('test-project', offers, matches, None, opt,
            expected_revision=before)
        after = (await store.get_project('test-project')).input_revision
        assert after != before
        assert (await store.get_latest_optimisation('test-project')).optimisation_run_id == opt.optimisation_run_id
        with pytest.raises(HTTPException) as error:
            await store.save_optimisation(opt, expected_revision=before)
        assert error.value.status_code == 409
        with pytest.raises(HTTPException):
            await store.update_requirements('test-project', reqs, constraints, expected_revision=before)


@pytest.mark.asyncio
async def test_approval_is_pinned_and_immutable_versions_survive_input_edits(database):
    async with database() as session:
        store = ProjectStore(session)
        row = await store.get_project('test-project')
        state = store.decode_project_state(row)
        draft = ActionDraftResponse(id=str(uuid.uuid4()), draft_type='rfq', subject='RFQ', body_markdown='Original')
        await store.save_action_draft(row.id, draft)
        approved = await store.update_action_draft(row.id, draft.id, ActionDraftUpdate(user_approved=True))
        assert approved.approved_by == 'default' and approved.approved_at
        assert approved.input_revision == row.input_revision
        edited = await store.update_action_draft(row.id, draft.id, ActionDraftUpdate(body_markdown='Edited'))
        assert not edited.user_approved and not edited.approved_by and edited.revision == 2
        with pytest.raises(HTTPException) as stale:
            await store.update_action_draft(row.id, draft.id, ActionDraftUpdate(body_markdown='Stale overwrite', expected_revision=1))
        assert stale.value.status_code == 409
        row = await store.get_project('test-project')
        versions = (await session.execute(select(ActionDraftVersionRow).where(
            ActionDraftVersionRow.draft_id == draft.id))).scalars().all()
        assert len(versions) == 3
        assert any('"user_approved":true' in version.payload_json for version in versions)
        state['requirements'][0].quantity += 1
        await store.update_requirements(row.id, state['requirements'], state['constraints'])
        assert await store.list_action_drafts(row.id) == []
        assert len((await session.execute(select(ActionDraftVersionRow))).scalars().all()) == 3


@pytest.mark.asyncio
async def test_project_metadata_does_not_invalidate_saved_inputs(database):
    async with database() as session:
        store = ProjectStore(session)
        revision = (await store.get_project('test-project')).input_revision
        await store.update_project_metadata('test-project', title='Renamed', archived=True)
        row = await store.get_project('test-project')
        assert row.title == 'Renamed' and row.archived and row.input_revision == revision
        assert (await store.list_projects())[0]['archived']
        assert await ProjectStore(session, 'other-buyer').update_project_metadata(row.id, title='Forged') is None

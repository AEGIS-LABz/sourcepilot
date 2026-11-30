import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.collaboration import CollaborationStore
from app.db.collaboration_models import ProjectInviteRow
from app.db.store import Base, ProjectStore, ResearchRunRow
from app.fixtures.demo_data import build_demo_dataset
from app.schemas import ActionDraftResponse, ActionDraftUpdate


@pytest.fixture
async def database():
    directory = Path(tempfile.mkdtemp(prefix="sourcepilot-collab-"))
    target = directory / 'team.db'
    engine = create_async_engine(f'sqlite+aiosqlite:///{target}')
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        reqs, constraints, _, _ = build_demo_dataset()
        await ProjectStore(session, 'owner').create_project('project', 'Team project', 'demo', reqs, constraints, [])
    yield factory
    await engine.dispose()
    target.unlink()
    directory.rmdir()


async def invite_and_accept(database, role, person):
    async with database() as session:
        invite = await CollaborationStore(ProjectStore(session, 'owner')).create_invite('project', f'{person}@example.test', role)
    async with database() as session:
        await CollaborationStore(ProjectStore(session, person)).accept_invite(invite['token'], f'{person}@example.test', True)
    return invite


@pytest.mark.asyncio
async def test_roles_revoke_and_cross_project_access(database):
    await invite_and_accept(database, 'buyer', 'buyer')
    await invite_and_accept(database, 'reviewer', 'reviewer')
    await invite_and_accept(database, 'approver', 'approver')
    for person, role in [('owner', 'owner'), ('buyer', 'buyer'), ('reviewer', 'reviewer'), ('approver', 'approver')]:
        async with database() as session:
            store = ProjectStore(session, person)
            assert await store.get_project_role('project') == role
            assert await store.get_project('project')
            await CollaborationStore(store).add_comment('project', 'Review this source')
            assert await store.get_project('unrelated') is None
    async with database() as session:
        store = ProjectStore(session, 'reviewer')
        state = store.decode_project_state(await store.get_project('project'))
        with pytest.raises(HTTPException) as error:
            await store.update_requirements('project', state['requirements'], state['constraints'])
        assert error.value.status_code == 403
        with pytest.raises(HTTPException):
            await CollaborationStore(store).create_invite('project', 'forged@example.test', 'buyer')
    async with database() as session:
        await CollaborationStore(ProjectStore(session, 'owner')).revoke_member('project', 'reviewer')
    async with database() as session:
        store = ProjectStore(session, 'reviewer')
        assert await store.get_project('project') is None
        with pytest.raises(HTTPException):
            await CollaborationStore(store).add_comment('project', 'Revoked')


@pytest.mark.asyncio
async def test_invite_requires_confirmed_bound_recipient_and_is_one_use(database):
    async with database() as session:
        invite = await CollaborationStore(ProjectStore(session, 'owner')).create_invite('project', 'buyer@example.test', 'buyer')
    async with database() as session:
        service = CollaborationStore(ProjectStore(session, 'buyer'))
        for email, confirmed in [('attacker@example.test', True), ('buyer@example.test', False)]:
            with pytest.raises(HTTPException):
                await service.accept_invite(invite['token'], email, confirmed)
        await service.accept_invite(invite['token'], 'BUYER@example.test', True)
        with pytest.raises(HTTPException):
            await service.accept_invite(invite['token'], 'buyer@example.test', True)


@pytest.mark.asyncio
async def test_expired_invite_and_owner_role_cannot_be_assigned(database):
    async with database() as session:
        service = CollaborationStore(ProjectStore(session, 'owner'))
        with pytest.raises(HTTPException):
            await service.create_invite('project', 'buyer@example.test', 'owner')
        invite = await service.create_invite('project', 'buyer@example.test', 'buyer')
        await session.execute(update(ProjectInviteRow).where(ProjectInviteRow.id == invite['id'])
            .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        await session.commit()
    async with database() as session:
        with pytest.raises(HTTPException):
            await CollaborationStore(ProjectStore(session, 'buyer')).accept_invite(invite['token'], 'buyer@example.test', True)


@pytest.mark.asyncio
async def test_approver_cannot_edit_and_buyer_cannot_approve(database):
    await invite_and_accept(database, 'buyer', 'buyer')
    await invite_and_accept(database, 'approver', 'approver')
    async with database() as session:
        owner = ProjectStore(session, 'owner')
        await owner.save_action_draft('project', ActionDraftResponse(id='draft', draft_type='rfq', subject='RFQ', body_markdown='Review'))
    async with database() as session:
        buyer = ProjectStore(session, 'buyer')
        with pytest.raises(HTTPException):
            await buyer.update_action_draft('project', 'draft', ActionDraftUpdate(user_approved=True))
    async with database() as session:
        approver = ProjectStore(session, 'approver')
        with pytest.raises(HTTPException):
            await approver.update_action_draft('project', 'draft', ActionDraftUpdate(body_markdown='Changed', user_approved=True))
        approved = await approver.update_action_draft('project', 'draft', ActionDraftUpdate(user_approved=True))
        assert approved.user_approved and approved.approved_by == 'approver'


@pytest.mark.asyncio
async def test_collaboration_endpoints_enforce_recipient_role_and_revocation(database):
    import httpx
    from fastapi import FastAPI
    from app.api.v1.collaboration import router
    from app.api.v1.routes import get_store
    from app.security.auth import AuthenticatedUser, get_current_user

    current = {'id': 'owner', 'email': 'owner@example.test', 'verified': True}
    app = FastAPI()
    app.include_router(router)

    async def user():
        return AuthenticatedUser(current['id'], current['email'], '', email_verified=current['verified'])

    async def store():
        async with database() as session:
            yield ProjectStore(session, current['id'])

    app.dependency_overrides[get_current_user] = user
    app.dependency_overrides[get_store] = store
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        response = await client.post('/api/v1/projects/project/invites', json={'recipient_email': 'reader@example.test', 'role': 'reviewer'})
        assert response.status_code == 200
        token = response.json()['token']
        current.update(id='reader', email='reader@example.test', verified=False)
        assert (await client.post('/api/v1/invites/accept', json={'token': token})).status_code == 403
        current['verified'] = True
        assert (await client.post('/api/v1/invites/accept', json={'token': token})).status_code == 200
        assert (await client.post('/api/v1/projects/project/comments', json={'body': 'Please verify shipping.'})).status_code == 200
        team = (await client.get('/api/v1/projects/project/team')).json()
        assert team['role'] == 'reviewer' and team['viewer_id'] == 'reader'
        assert team['comments'][0]['body'] == 'Please verify shipping.'
        assert (await client.post('/api/v1/projects/project/invites', json={'recipient_email': 'other@example.test', 'role': 'buyer'})).status_code == 403
        assert (await client.get('/api/v1/projects/unrelated/team')).status_code == 404
        current.update(id='owner', email='owner@example.test')
        assert (await client.delete('/api/v1/projects/project/members/reader')).status_code == 200
        current.update(id='reader', email='reader@example.test')
        assert (await client.get('/api/v1/projects/project/team')).status_code == 404


@pytest.mark.asyncio
async def test_shared_research_read_is_nonmutating_and_other_buyers_cannot_cancel(database):
    await invite_and_accept(database, 'buyer', 'buyer')
    await invite_and_accept(database, 'buyer', 'other-buyer')
    await invite_and_accept(database, 'reviewer', 'reviewer')
    run_id = str(uuid.uuid4())
    async with database() as session:
        buyer = ProjectStore(session, 'buyer')
        revision = (await buyer.get_project('project')).input_revision
        await buyer.create_research_run('project', run_id, revision)
        await session.execute(update(ResearchRunRow).where(ResearchRunRow.id == run_id).values(
            updated_at=datetime.now(timezone.utc) - timedelta(minutes=11)))
        await session.commit()
    async with database() as session:
        reviewer = ProjectStore(session, 'reviewer')
        assert (await reviewer.get_research_run(run_id))['status'] == 'interrupted'
        stored = (await session.execute(select(ResearchRunRow).where(ResearchRunRow.id == run_id))).scalar_one()
        assert stored.status == 'running'
        other = ProjectStore(session, 'other-buyer')
        with pytest.raises(HTTPException) as denied:
            await other.finish_research_run(run_id, 'cancelled')
        assert denied.value.status_code == 403
    async with database() as session:
        owner = ProjectStore(session, 'owner')
        await owner.finish_research_run(run_id, 'cancelled')
        assert (await owner.get_research_run(run_id))['status'] == 'cancelled'

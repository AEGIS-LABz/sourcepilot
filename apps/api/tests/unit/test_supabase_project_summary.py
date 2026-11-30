import json
from types import SimpleNamespace

import httpx
import pytest

from app.db.store import ProjectStore
from app.db.supabase_store import SupabaseProjectStore
from app.fixtures.demo_data import build_demo_dataset
from app.optimiser.solver import optimise_procurement


@pytest.mark.asyncio
async def test_dashboard_embeds_only_latest_run_without_serial_requests(monkeypatch):
    monkeypatch.setattr('app.db.supabase_store.get_settings', lambda: SimpleNamespace(
        supabase_url='https://database.test', supabase_publishable_key='public-test'))
    reqs, constraints, offers, matches = build_demo_dataset()
    opt = optimise_procurement('project', reqs, offers, matches, constraints)
    requirements = [r.model_dump(mode='json') for r in reqs]
    project = {'id': 'project', 'owner_id': 'buyer', 'title': 'Project', 'source_type': 'demo', 'status': 'optimised',
        'archived': False, 'requirements_json': requirements, 'constraints_json': constraints.model_dump(mode='json'),
        'input_revision': 'revision-current', 'updated_at': '2026-11-30T00:00:00Z'}
    payload = opt.model_dump(mode='json')
    payload['_input_hash'] = ProjectStore._input_hash(SimpleNamespace(
        requirements_json=json.dumps(requirements), constraints_json=constraints.model_dump_json()))
    payload['_input_revision'] = project['input_revision']
    project['latest_run'] = [{'payload_json': payload}]
    stale = {**project, 'id': 'stale-project', 'input_revision': 'revision-newer'}
    seen = []

    def respond(request):
        seen.append(request)
        assert request.url.params['latest_run.limit'] == '1'
        assert request.url.params['latest_run.order'] == 'created_at.desc'
        return httpx.Response(200, json=[project, stale])

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        summary = await SupabaseProjectStore(client, 'buyer', 'test-token').list_projects()
    assert len(seen) == 1
    assert summary[0]['best_cost_paise'] is not None
    assert summary[1]['best_cost_paise'] is None

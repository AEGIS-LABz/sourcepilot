"""Offer decisions must not leave plans hidden behind a stale input revision."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as value:
        yield value


def project(client):
    result = client.post('/api/v1/projects/load-demo?include_quotation=false')
    assert result.status_code == 200
    pid = result.json()['project_id']
    return pid, client.get(f'/api/v1/projects/{pid}').json()


def test_remove_restore_atomically_refreshes_saved_plans_and_revision(client):
    pid, before = project(client)
    old_plan = before['optimisation']['plans'][0]
    oid = old_plan['line_items'][0]['offer_id']
    old_revision = before['input_revision']
    removed = client.post(f'/api/v1/projects/{pid}/offers/{oid}/override', json={
        'dismissed': True, 'reason': 'Review supplier', 'expected_revision': old_revision})
    assert removed.status_code == 200
    update = removed.json()
    assert update['user_dismissed'] is True
    assert update['input_revision'] != old_revision
    current = client.get(f'/api/v1/projects/{pid}').json()
    assert current['optimisation'] is not None
    assert current['optimisation']['optimisation_run_id'] == update['optimisation']['optimisation_run_id']
    assert all(line['offer_id'] != oid for plan in current['optimisation']['plans'] for line in plan['line_items'])
    assert client.get(f'/api/v1/projects/{pid}/export?format=csv&plan_id={old_plan["id"]}').status_code == 409
    # Preserve the guard. The old UI incorrectly made exactly this follow-up call.
    assert client.post(f'/api/v1/projects/{pid}/optimise', json={'expected_revision': old_revision}).status_code == 409
    restored = client.post(f'/api/v1/projects/{pid}/offers/{oid}/override', json={
        'dismissed': False, 'expected_revision': current['input_revision']})
    assert restored.status_code == 200
    reloaded = client.get(f'/api/v1/projects/{pid}').json()
    assert reloaded['matches_by_offer'][oid]['user_dismissed'] is False
    assert reloaded['optimisation']['optimisation_run_id'] == restored.json()['optimisation']['optimisation_run_id']


def test_approval_refreshes_plans_and_stale_decisions_cannot_overwrite_them(client):
    pid, before = project(client)
    before['requirements'][0]['hard_specs']['connector_type'] = 'USB-C'
    edited = client.put(f'/api/v1/projects/{pid}/requirements', json={
        'requirements': before['requirements'], 'constraints': before['constraints'],
        'expected_revision': before['input_revision']})
    assert edited.status_code == 200
    before = client.get(f'/api/v1/projects/{pid}').json()
    oid = next(oid for oid, match in before['matches_by_offer'].items()
               if match['match_status'] == 'insufficient_evidence')
    accepted = client.post(f'/api/v1/projects/{pid}/offers/{oid}/override', json={
        'approved': True, 'reason': 'Buyer checked source', 'expected_revision': before['input_revision']})
    assert accepted.status_code == 200
    current = client.get(f'/api/v1/projects/{pid}').json()
    assert current['matches_by_offer'][oid]['user_override_approved'] is True
    assert current['optimisation']['optimisation_run_id'] == accepted.json()['optimisation']['optimisation_run_id']
    stale = client.post(f'/api/v1/projects/{pid}/offers/{oid}/override', json={
        'dismissed': True, 'expected_revision': before['input_revision']})
    assert stale.status_code == 409
    unchanged = client.get(f'/api/v1/projects/{pid}').json()
    assert unchanged['input_revision'] == current['input_revision']
    assert unchanged['matches_by_offer'][oid]['user_dismissed'] is False
    assert unchanged['optimisation']['optimisation_run_id'] == current['optimisation']['optimisation_run_id']

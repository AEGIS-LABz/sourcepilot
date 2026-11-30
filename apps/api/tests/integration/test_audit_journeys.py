"""Buyer review, revision conflicts and reconnectable research boundaries."""
import uuid
import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.fixtures.demo_data import build_demo_dataset
from app.schemas import ScrapingdogTelemetrySummary
from app.scrapingdog.client import ScrapingdogClient


@pytest.fixture
def client():
    with TestClient(app) as value:
        yield value


def test_requirement_preview_then_reviewed_creation_and_metadata(client):
    before = len(client.get('/api/v1/projects').json()['projects'])
    preview = client.post('/api/v1/projects/extract-requirements', data={
        'text': 'Need 2 ESP32 38-pin boards, budget ₹5000', 'preview': 'true'})
    assert preview.status_code == 200
    assert len(client.get('/api/v1/projects').json()['projects']) == before
    body = preview.json()
    assert client.post('/api/v1/projects', json={**{key: body[key] for key in ('requirements','constraints')}, 'title':'   '}).status_code == 422
    body['requirements'][0]['quantity'] = 3
    result = client.post('/api/v1/projects', json={key: body[key] for key in ('title','requirements','constraints')})
    assert result.status_code == 201
    pid = result.json()['project_id']
    row = client.get(f'/api/v1/projects/{pid}').json()
    assert row['requirements'][0]['quantity'] == 3
    revision = row['input_revision']
    assert client.patch(f'/api/v1/projects/{pid}', json={'title':'Reviewed request','archived':True}).status_code == 200
    assert client.get(f'/api/v1/projects/{pid}').json()['input_revision'] == revision
    assert client.patch(f'/api/v1/projects/{pid}', json={'title':'  '}).status_code == 422
    assert client.patch(f'/api/v1/projects/{pid}', json={'archived':False}).json()['archived'] is False
    copy = client.post(f'/api/v1/projects/{pid}/duplicate').json()
    duplicated = client.get(f"/api/v1/projects/{copy['project_id']}").json()
    assert duplicated['requirements'][0]['id'] != row['requirements'][0]['id']
    assert duplicated['offers_by_req'] == {}
    assert duplicated['optimisation'] is None


def test_quote_confirmation_keeps_exact_preview_without_reextraction(client, monkeypatch):
    preview = client.post('/api/v1/quotations/audit', data={'preview':'true',
        'text':'Supplier: QA\n1 | ESP32 38-pin | 2 | 500 | 1100\nSUBTOTAL: 1100\nGRAND TOTAL: 1100'})
    assert preview.status_code == 200
    pid = preview.json()['project_id']
    row = client.get(f'/api/v1/projects/{pid}').json()
    assert row['status'] == 'quotation_preview'
    monkeypatch.setattr('app.api.v1.routes.parse_and_audit_quotation', lambda *a,**kw: pytest.fail('Preview must not be re-extracted'))
    assert client.post(f'/api/v1/quotations/{pid}/confirm').status_code == 200
    saved = client.get(f'/api/v1/projects/{pid}').json()
    assert saved['quotation'] == row['quotation']
    assert saved['status'] == 'confirmed'


def test_old_plan_actions_and_requirement_edits_return_conflict(client):
    pid = client.post('/api/v1/projects/load-demo?include_quotation=false').json()['project_id']
    row = client.get(f'/api/v1/projects/{pid}').json()
    old = row['optimisation']['plans'][0]['id']
    assert client.post(f'/api/v1/projects/{pid}/actions/generate',json={'draft_type':'unsupported'}).status_code == 422
    row['requirements'][0]['quantity'] += 1
    body = {'requirements':row['requirements'],'constraints':row['constraints'],'expected_revision':row['input_revision']}
    assert client.put(f'/api/v1/projects/{pid}/requirements',json=body).status_code == 200
    assert client.put(f'/api/v1/projects/{pid}/requirements',json=body).status_code == 409
    assert client.post(f'/api/v1/projects/{pid}/optimise',json={'expected_revision':row['input_revision']}).status_code == 409
    assert client.post(f'/api/v1/projects/{pid}/actions/generate',json={'plan_id':old}).status_code == 409


def test_images_are_rejected_with_actionable_format_error(client):
    image = b'\x89PNG\r\n\x1a\n' + b'not-a-real-document'
    result = client.post('/api/v1/quotations/audit',files={'file':('scan.png',image,'image/png')})
    assert result.status_code == 422
    assert 'OCR' in result.json()['detail']


def test_research_status_not_leaked_for_missing_run(client):
    missing = str(uuid.uuid4())
    assert client.get(f'/api/v1/research/{missing}').status_code == 404
    assert client.get(f'/api/v1/research/{missing}/events').status_code == 404
    assert client.post(f'/api/v1/research/{missing}/cancel').status_code == 404


def test_saved_research_events_reconnect_and_duplicate_start_is_idempotent(client, monkeypatch):
    _, _, offers, matches = build_demo_dataset()
    async def research(self, requirements, constraints, emit=None):
        if emit:
            emit('research_started', {'items':len(requirements)})
        await asyncio.sleep(.05)
        return offers, matches, ScrapingdogTelemetrySummary(
            requests_made=0, successful_requests=0, failed_requests=0, cache_hits=0,
            credits_consumed=0, credit_accounting_note='Offline test transport; no provider calls',
            by_endpoint={}, sources_discovered=0, offers_extracted=0, duplicates_removed=0,
            incompatible_rejected=0, evidence_coverage_pct=0, research_duration_ms=0,
            optimisation_duration_ms=0)
    monkeypatch.setattr('app.api.v1.routes.ResearchOrchestrator.research_requirements', research)
    monkeypatch.setattr(ScrapingdogClient, 'has_api_key', property(lambda self: True))
    pid = client.post('/api/v1/projects/load-demo?include_quotation=false').json()['project_id']
    body = {'idempotency_key':'offline-reconnect-test'}
    first = client.post(f'/api/v1/projects/{pid}/research',json=body).json()
    duplicate = client.post(f'/api/v1/projects/{pid}/research',json=body).json()
    assert duplicate['research_run_id'] == first['research_run_id']
    events = client.get(first['stream_url'])
    assert events.status_code == 200
    assert 'event: research_started' in events.text
    assert 'event: optimisation_complete' in events.text
    assert '"status": "completed"' in events.text
    reconnect = client.get(first['stream_url'],headers={'Last-Event-ID':'1'})
    assert 'event: research_started' not in reconnect.text
    assert 'event: done' in reconnect.text
    assert client.get(f"/api/v1/research/{first['research_run_id']}").json()['status'] == 'completed'

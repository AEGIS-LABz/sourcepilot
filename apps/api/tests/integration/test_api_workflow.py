"""End-to-end FastAPI integration tests for SourcePilot workflows."""

import json
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_health_and_demo_benchmark_rescue_action_export(client: TestClient):
    h = client.get("/api/v1/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    # 1. Load explicitly labelled demo benchmark
    demo = client.post("/api/v1/projects/load-demo?include_quotation=true")
    assert demo.status_code == 200
    data = demo.json()
    pid = data["project_id"]
    assert data["is_demo_cached"] is True
    opt = data["optimisation"]
    assert opt["solver_status"] == "optimal"
    assert len(opt["plans"]) >= 3

    # Verify naive baseline is compared and rejected variants exist
    detail = client.get(f"/api/v1/projects/{pid}").json()
    rejected = [m for m in detail["matches_by_offer"].values() if m["match_status"] == "incompatible"]
    assert len(rejected) >= 3  # 30-pin ESP32, DHT11, 25W soldering iron, 12V 1A adapter

    # 2. Run TC-11 Procurement Rescue: disable Robu.in
    rescue = client.post(
        f"/api/v1/projects/{pid}/rescue",
        json={"disabled_suppliers": ["robu.in"]},
    )
    assert rescue.status_code == 200
    r_data = rescue.json()
    assert len(r_data["switched_items"]) >= 1
    rev_plans = r_data["revised_optimisation"]["plans"]
    assert rev_plans
    for li in rev_plans[0]["line_items"]:
        assert li["supplier_domain"] != "robu.in"

    # 3. Generate Negotiation Email & RFQ
    act = client.post(
        f"/api/v1/projects/{pid}/actions/generate",
        json={"draft_type": "negotiation_email"},
    )
    assert act.status_code == 201
    assert "Quotation Review" in act.json()["subject"]

    # 4. Export CSV & Markdown
    csv_resp = client.get(f"/api/v1/projects/{pid}/export?format=csv")
    assert csv_resp.status_code == 200
    assert "Item,Supplier,Domain" in csv_resp.text

    md_resp = client.get(f"/api/v1/projects/{pid}/export?format=md")
    assert md_resp.status_code == 200
    assert "SourcePilot Purchasing Approval Summary" in md_resp.text


def test_nl_extraction_and_quotation_audit_endpoints(client: TestClient):
    resp = client.post(
        "/api/v1/projects/extract-requirements",
        data={
            "text": "Budget ₹25000, max 2 suppliers, pincode 302022. Need 10 ESP32 38-pin boards, 10 HC-SR04 sensors."
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["constraints"]["budget_paise"] == 2500000
    assert body["constraints"]["max_suppliers"] == 2
    assert len(body["requirements"]) >= 2

    q_resp = client.post(
        "/api/v1/quotations/audit",
        data={
            "text": "Supplier: Test Vendor\n1 | ESP32 38-pin | 5 | 500 | 2600\nSUBTOTAL: 2600\nGRAND TOTAL: 2600",
            "redact_pii": "true",
        },
    )
    assert q_resp.status_code == 200
    q_body = q_resp.json()
    assert q_body["audit_report"]["lines"][0]["audit_classification"] == "verified_discrepancy"

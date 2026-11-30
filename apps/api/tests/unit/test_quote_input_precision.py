"""Fallback extraction must never silently alter purchasing quantities or prices."""
import pytest
from fastapi.testclient import TestClient

from app.agents.llm_adapter import LLMAdapter
from app.main import app
from app.quotation.auditor import parse_and_audit_quotation


def test_product_names_containing_header_words_are_preserved():
    report, requirements = parse_and_audit_quotation("test", "1 | Item adapter | 2 | 100 | 200\n2 | Total sensor kit | 1 | 50 | 50", LLMAdapter())
    assert len(report.lines) == len(requirements) == 2
    assert report.computed_subtotal_paise == 25000


@pytest.mark.parametrize("quantity,price", [("1.5", "100"), ("-2", "100"), ("0", "100"), ("2", "-100"), ("2", "100.001")])
def test_invalid_quantities_and_prices_return_actionable_error(quantity, price):
    with TestClient(app) as client:
        response = client.post("/api/v1/quotations/audit", data={"text": f"1 | HC-SR04 | {quantity} | {price} | 200"})
    assert response.status_code == 422
    assert "Quotation line 1" in response.json()["detail"]


def test_currency_labels_and_whole_decimal_quantities_are_supported():
    report, requirements = parse_and_audit_quotation("test", "Description | Qty | Unit price | Total\n1 | HC-SR04 | 2.0 pcs | INR 1,000.50 | 2,001.00 INR", LLMAdapter())
    assert requirements[0].quantity == 2
    assert report.computed_subtotal_paise == 200100
    assert report.lines[0].computed_line_total_paise == report.lines[0].declared_line_total_paise

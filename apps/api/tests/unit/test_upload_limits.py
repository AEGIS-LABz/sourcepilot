"""Oversized documents must be rejected before full buffering or extraction."""
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.v1.routes import _read_document_upload
from app.config import get_settings
from app.main import app


@pytest.mark.asyncio
async def test_upload_reader_never_requests_unbounded_content():
    upload = AsyncMock()
    upload.read.return_value = b"x" * 9
    with pytest.raises(HTTPException) as failure:
        await _read_document_upload(upload, 8)
    assert failure.value.status_code == 413
    upload.read.assert_awaited_once_with(9)


@pytest.mark.parametrize("route", ["/projects/extract-requirements", "/quotations/audit"])
def test_oversized_documents_rejected_at_both_entry_points(route, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 8)
    with TestClient(app) as client:
        response = client.post(f"/api/v1{route}", files={"file": ("bom.txt", b"x" * 9, "text/plain")})
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_exact_size_document_is_preserved():
    upload = AsyncMock()
    upload.read.return_value = b"quantity"
    assert await _read_document_upload(upload, 8) == b"quantity"

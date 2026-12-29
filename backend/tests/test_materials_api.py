"""API-level tests for POST /materials/ingest."""

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.tests.auth_helpers import owned_assessment  # noqa: F401 (fixture)

client = TestClient(app)
AID = {"id": ""}  # the assessment the signed-in owner works on, for each test


@pytest.fixture(autouse=True)
def signed_in_owner(owned_assessment):  # noqa: F811
    headers, AID["id"] = owned_assessment
    client.headers.clear()
    client.headers.update(headers)


def test_materials_route_registered():
    paths = client.app.openapi()["paths"]  # /openapi.json itself is off by default
    assert "/materials/ingest" in paths


def test_ingest_txt_model_answer_via_api():
    r = client.post(
        "/materials/ingest",
        files={"file": ("answers.txt", b"Q1. Explain TCP.\nTCP is a connection-oriented transport protocol.", "text/plain")},
        data={"kind": "model_answer", "assessment_id": AID["id"]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["extraction_engine"] == "txt"
    assert body["questions"][0]["question_id"] == "Q1"
    assert "TCP" in body["questions"][0]["model_answer"]


def test_ingest_rejects_invalid_kind():
    r = client.post(
        "/materials/ingest",
        files={"file": ("a.txt", b"Q1. x", "text/plain")},
        data={"kind": "bogus", "assessment_id": AID["id"]},
    )
    assert r.status_code == 422


def test_ingest_rejects_unsupported_extension():
    r = client.post(
        "/materials/ingest",
        files={"file": ("answers.xlsx", b"whatever", "application/octet-stream")},
        data={"kind": "model_answer", "assessment_id": AID["id"]},
    )
    assert r.status_code == 400
    assert "Unsupported file type" in r.json()["detail"]


def test_ingest_rejects_empty_file():
    r = client.post(
        "/materials/ingest",
        files={"file": ("empty.txt", b"", "text/plain")},
        data={"kind": "model_answer", "assessment_id": AID["id"]},
    )
    assert r.status_code == 400

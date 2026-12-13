"""The older /handwritten, /evaluation and /materials endpoints are faculty-only, like the
database-backed workflow: no key, a wrong key, or the student key is rejected before any work runs."""
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.tests.auth_helpers import FACULTY_HEADERS, STUDENT_HEADERS, role_keys  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures("role_keys")

client = TestClient(app)

LEGACY_ROUTES = [
    ("POST", "/handwritten/ocr"),
    ("POST", "/handwritten/segment"),
    ("POST", "/handwritten/evaluate"),
    ("POST", "/evaluation/evaluate"),
    ("GET", "/evaluation/trace/some-trace"),
    ("GET", "/materials/types"),
    ("POST", "/materials/ingest"),
    ("POST", "/materials/approve"),
    ("GET", "/materials/status/some-assessment"),
]


def test_every_legacy_route_is_covered():
    registered = {(meth.upper(), path.replace("{trace_id}", "some-trace").replace("{assessment_id}", "some-assessment"))
                  for path, ops in app.openapi()["paths"].items()
                  if path.startswith(("/handwritten", "/evaluation", "/materials"))
                  for meth in ops}
    assert registered == set(LEGACY_ROUTES)


@pytest.mark.parametrize("method,path", LEGACY_ROUTES)
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong-key"}, STUDENT_HEADERS],
                         ids=["no-key", "wrong-key", "student-key"])
def test_legacy_routes_reject_non_faculty(method, path, headers):
    r = client.request(method, path, headers=headers)
    assert r.status_code == 401


@pytest.mark.parametrize("method,path", LEGACY_ROUTES)
def test_legacy_routes_fail_closed_when_auth_unconfigured(method, path, monkeypatch):
    monkeypatch.delenv("FACULTY_API_KEY")
    assert client.request(method, path, headers=FACULTY_HEADERS).status_code == 503


def test_faculty_key_is_accepted():
    assert client.get("/materials/types", headers=FACULTY_HEADERS).status_code == 200
    r = client.post("/handwritten/segment", json={"text": "Q1. An answer"}, headers=FACULTY_HEADERS)
    assert r.status_code == 200
    assert r.json()["segments"][0]["question_id"] == "Q1"


def test_health_stays_public():
    assert client.get("/health").status_code == 200

"""An unhandled exception must reach a browser as a readable, generic 500 (with CORS headers)."""
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services import materials_service
from backend.tests.test_assessment_workflow import F, env  # noqa: F401 (env is a fixture)

BODY = {"subject_code": "CN", "subject_name": "Computer Networks", "title": "Quiz 1"}
ORIGIN = "http://localhost:3000"


def _crash(*_a, **_kw):
    raise RuntimeError("secret-internal-detail")


def test_unhandled_error_is_a_generic_500_with_cors_headers(env, monkeypatch):
    monkeypatch.setattr(materials_service, "create_assessment", _crash)
    client = TestClient(app, raise_server_exceptions=False)
    r = client.post("/assessments", json=BODY, headers={**F, "Origin": ORIGIN})
    assert r.status_code == 500
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert r.json()["detail"].startswith("Internal server error")
    assert "secret-internal-detail" not in r.text


def test_unhandled_error_still_reaches_the_server_log(env, monkeypatch):
    monkeypatch.setattr(materials_service, "create_assessment", _crash)
    with pytest.raises(RuntimeError, match="secret-internal-detail"):  # re-raised, so uvicorn logs the traceback
        env.post("/assessments", json=BODY, headers=F)

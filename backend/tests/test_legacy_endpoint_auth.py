"""The older /handwritten, /evaluation and /materials endpoints are for faculty accounts, like the database-backed
workflow: no session, an old role key, a student or an admin session is refused before any work runs."""
import pytest

from backend.app.main import app
from backend.tests.auth_helpers import deactivate, sign_in
from backend.tests.test_assessment_workflow import F, env, setup_assessment  # noqa: F401 (throwaway database)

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
@pytest.mark.parametrize("caller,status", [("none", 401), ("old-key", 401), ("student", 403), ("admin", 403),
                                           ("deactivated", 401)])
def test_legacy_routes_refuse_everyone_but_faculty(env, method, path, caller, status):  # noqa: F811
    headers = {"none": lambda: {}, "old-key": lambda: {"Authorization": "Bearer tf-Qm7xVb2LkR9sWc4HnZ8pYd3GjT6uEa"},
               "student": lambda: sign_in("student"), "admin": lambda: sign_in("admin"),
               "deactivated": lambda: sign_in("faculty")}[caller]()
    if caller == "deactivated":
        deactivate(headers)
    assert env.request(method, path, headers=headers).status_code == status


def test_a_faculty_account_is_accepted(env):  # noqa: F811
    assert env.get("/materials/types", headers=F).status_code == 200
    aid = setup_assessment(env)
    assert env.post("/handwritten/segment", json={"text": "Q1. An answer"}, headers=F).status_code == 422  # which one?
    assert env.post("/handwritten/segment", json={"text": "Q1. An answer", "assessment_id": aid},
                    headers=sign_in("faculty")).status_code == 404  # not a member
    r = env.post("/handwritten/segment", json={"text": "Q1. An answer", "assessment_id": aid}, headers=F)
    assert r.status_code == 200
    assert r.json()["segments"][0]["question_id"] == "Q1"


def test_health_stays_public(env):  # noqa: F811
    assert env.get("/health").status_code == 200

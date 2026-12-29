"""Every route has a declared access rule, and the rule is checked by calling the route.

A new route fails test_every_route_has_a_declared_policy until it is added below, so no endpoint ships with access
nobody decided on. This checks who gets past authentication; which assessment they may then touch is checked in
test_assessment_access.py."""
import pytest
from fastapi.testclient import TestClient
from starlette.routing import Route

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.auth_helpers import OLD_KEY

OK = "ok"  # anything but 401 and 403
# "old key": an Authorization header with the value FACULTY_API_KEY still has in this test's environment, as a
# deployment that never cleaned its .env would. "deactivated": a faculty account deactivated after it signed in.
CALLERS = ("anonymous", "old key", "deactivated", "admin", "faculty", "student")
_NOBODY = {"anonymous": 401, "old key": 401, "deactivated": 401}
# For each kind of route, what each kind of caller gets.
RULES = {
    "public": dict.fromkeys(CALLERS, OK),
    "session": {**_NOBODY, "admin": OK, "faculty": OK, "student": OK},
    "staff session": {**_NOBODY, "admin": OK, "faculty": OK, "student": 403},
    "admin session": {**_NOBODY, "admin": OK, "faculty": 403, "student": 403},
    "student": {**_NOBODY, "admin": 403, "faculty": 403, "student": OK},
    # Faculty work outside any one assessment's routes, and creating one: faculty accounts, not admins.
    "faculty": {**_NOBODY, "admin": 403, "faculty": OK, "student": 403},
    # Per-assessment routes, membership changes included: past authentication here; the membership check decides next
    # (404 for non-members, admins only for members), see test_assessment_access.py.
    "assessment": {**_NOBODY, "admin": OK, "faculty": OK, "student": 403},
}

POLICIES = {
    ("GET", "/"): "public",
    ("GET", "/health"): "public",
    ("GET", "/health/ready"): "public",  # says only which check failed
    ("POST", "/auth/login"): "public",  # checks the password itself
    ("POST", "/auth/logout"): "session",
    ("GET", "/auth/me"): "session",
    ("POST", "/auth/password"): "session",
    ("POST", "/auth/register"): "public",  # checks the invitation code itself
    ("POST", "/auth/reset-password"): "public",  # checks the reset code itself
    ("POST", "/auth/invites"): "staff session",
    ("GET", "/auth/invites"): "staff session",
    ("POST", "/auth/invites/{invite_id}/revoke"): "staff session",
    ("GET", "/auth/admin/users"): "admin session",
    ("POST", "/auth/admin/users/{user_id}/deactivate"): "admin session",
    ("POST", "/auth/admin/users/{user_id}/activate"): "admin session",
    ("POST", "/auth/admin/users/{user_id}/reset-code"): "admin session",
    ("GET", "/students/me/results"): "student",
    ("GET", "/students/me/progress"): "student",
    ("GET", "/students/me/notices"): "student",
    ("GET", "/students/me/assessments"): "student",
    ("GET", "/students/me/assessments/{assessment_id}"): "student",
    ("POST", "/students/me/assessments/{assessment_id}/submissions"): "student",
    **{route: "faculty" for route in [
        ("POST", "/evaluation/evaluate"), ("GET", "/evaluation/trace/{trace_id}"),
        ("POST", "/handwritten/ocr"), ("POST", "/handwritten/segment"), ("POST", "/handwritten/evaluate"),
        ("GET", "/materials/types"), ("POST", "/materials/ingest"), ("POST", "/materials/approve"),
        ("GET", "/materials/status/{assessment_id}"), ("POST", "/assessments"),
        # Roster and student settings: faculty members of the assessment (admins are members of nothing).
        ("GET", "/assessments/{assessment_id}/students"), ("POST", "/assessments/{assessment_id}/students"),
        ("DELETE", "/assessments/{assessment_id}/students/{roll_no}"),
        ("POST", "/assessments/{assessment_id}/students/{roll_no}/replacement"),
        ("DELETE", "/assessments/{assessment_id}/students/{roll_no}/replacement"),
        ("GET", "/assessments/{assessment_id}/instructions"),
        ("POST", "/assessments/{assessment_id}/instructions/corrections"),
        ("GET", "/assessments/{assessment_id}/student-access"), ("PATCH", "/assessments/{assessment_id}/student-access"),
    ]},
    # Course plans: the plan's owner only, checked in services/course_plans.py (404 for everyone else).
    **{route: "faculty" for route in [
        ("GET", "/faculty/overview"), ("GET", "/course-plans"), ("POST", "/course-plans"),
        ("GET", "/course-plans/{plan_id}"), ("DELETE", "/course-plans/{plan_id}"),
        ("PATCH", "/course-plans/{plan_id}/term"), ("PATCH", "/course-plans/{plan_id}/programme"),
        ("PATCH", "/course-plans/{plan_id}/method"), ("PATCH", "/course-plans/{plan_id}/weights"), ("DELETE", "/course-plans/{plan_id}/weights"),
        ("PATCH", "/course-plans/{plan_id}/targets"), ("GET", "/course-plans/{plan_id}/weak-outcomes"),
        ("GET", "/course-plans/{plan_id}/trend"), ("GET", "/course-plans/{plan_id}/report"),
        # Programmes: their owner only, in the same way.
        ("GET", "/programmes"), ("POST", "/programmes"), ("PATCH", "/programmes/{programme_id}"), ("DELETE", "/programmes/{programme_id}"),
        ("GET", "/programmes/{programme_id}/attainment"), ("GET", "/programmes/{programme_id}/export"),
        ("GET", "/course-plans/{plan_id}/programme-attainment"),
        ("GET", "/course-plans/{plan_id}/distribution"), ("GET", "/course-plans/{plan_id}/students"),
        ("GET", "/course-plans/{plan_id}/export/{report}"), ("GET", "/faculty/course-comparison"),
        # Members of the assessment, graders included (404 for everyone else).
        ("GET", "/assessments/{assessment_id}/distribution"),
        ("PATCH", "/course-plans/{plan_id}/rule"), ("DELETE", "/course-plans/{plan_id}/rule"),
        ("POST", "/course-plans/{plan_id}/outcomes"), ("PATCH", "/course-plans/{plan_id}/outcomes/{outcome_id}"),
        ("DELETE", "/course-plans/{plan_id}/outcomes/{outcome_id}"),
        ("POST", "/course-plans/{plan_id}/programme-outcomes"),
        ("PATCH", "/course-plans/{plan_id}/programme-outcomes/{outcome_id}"),
        ("DELETE", "/course-plans/{plan_id}/programme-outcomes/{outcome_id}"),
        ("PATCH", "/course-plans/{plan_id}/mappings"), ("GET", "/course-plans/{plan_id}/questions"),
        ("PATCH", "/course-plans/{plan_id}/questions/{question_id}"), ("GET", "/course-plans/{plan_id}/attainment"),
    ]},
    **{route: "assessment" for route in [
        ("GET", "/assessments"), ("GET", "/assessments/{assessment_id}"),
        ("POST", "/assessments/{assessment_id}/documents"),
        ("PATCH", "/assessments/{assessment_id}/subquestions/{subquestion_id}"), ("PATCH", "/assessments/{assessment_id}/term"),
        ("POST", "/assessments/{assessment_id}/approve"), ("POST", "/assessments/{assessment_id}/submissions"),
        ("POST", "/submissions/{submission_id}/process"), ("POST", "/submissions/{submission_id}/confirm-ocr"),
        ("POST", "/submissions/{submission_id}/evaluate"), ("GET", "/submissions/{submission_id}"),
        ("GET", "/submissions/{submission_id}/page/{page}"), ("GET", "/submissions/{submission_id}/file"), ("PATCH", "/responses/{response_id}/text"),
        ("POST", "/responses/{response_id}/review"), ("POST", "/submissions/{submission_id}/publish"),
        ("POST", "/submissions/{submission_id}/unpublish"),
        ("GET", "/assessments/{assessment_id}/dashboard"), ("GET", "/assessments/{assessment_id}/audit"),
    ]},
    **{route: "assessment" for route in [
        ("GET", "/assessments/{assessment_id}/members"), ("POST", "/assessments/{assessment_id}/members"),
        ("DELETE", "/assessments/{assessment_id}/members/{user_id}"),
    ]},
}


def registered_routes() -> set:
    api = {(m.upper(), p) for p, ops in app.openapi()["paths"].items() for m in ops}
    plain = {(m, r.path) for r in app.routes if type(r) is Route for m in r.methods if m != "HEAD"}
    return api | plain


def _url(path: str) -> str:
    return (path.replace("{page}", "1").replace("{report}", "co-attainment").replace("{trace_id}", "some-trace")
            .replace("{assessment_id}", "00000000-0000-0000-0000-000000000001")
            .replace("{subquestion_id}", "00000000-0000-0000-0000-000000000002")
            .replace("{submission_id}", "00000000-0000-0000-0000-000000000003")
            .replace("{response_id}", "00000000-0000-0000-0000-000000000004")
            .replace("{invite_id}", "00000000-0000-0000-0000-000000000005")
            .replace("{user_id}", "00000000-0000-0000-0000-000000000006")
            .replace("{programme_id}", "00000000-0000-0000-0000-000000000010")
            .replace("{plan_id}", "00000000-0000-0000-0000-000000000007")
            .replace("{outcome_id}", "00000000-0000-0000-0000-000000000008")
            .replace("{question_id}", "00000000-0000-0000-0000-000000000009"))


def test_every_route_has_a_declared_policy():
    assert registered_routes() == set(POLICIES)


def test_no_route_path_starts_with_a_parameter():
    """Such a route could match /auth/..., the one path prefix the session-before-body check lets through."""
    assert not [p for _, p in POLICIES if p.startswith("/{")]
    assert {p for _, p in POLICIES if p.startswith("/auth/")} == {
        "/auth/login", "/auth/logout", "/auth/me", "/auth/password", "/auth/register", "/auth/reset-password",
        "/auth/invites", "/auth/invites/{invite_id}/revoke", "/auth/admin/users",
        "/auth/admin/users/{user_id}/deactivate", "/auth/admin/users/{user_id}/activate",
        "/auth/admin/users/{user_id}/reset-code"}


ROUTES = sorted(POLICIES)


@pytest.mark.parametrize("db_engine", ["sqlite"], indirect=True)
@pytest.mark.parametrize("method,path", ROUTES, ids=[f"{m} {p}" for m, p in ROUTES])
def test_each_route_enforces_its_policy(client, method, path, monkeypatch):
    monkeypatch.setenv("FACULTY_API_KEY", OLD_KEY)
    clients = {"anonymous": (TestClient(app), {}), "old key": (TestClient(app), {"Authorization": f"Bearer {OLD_KEY}"})}
    for role in ("admin", "faculty", "student", "deactivated"):
        make_user(email=f"{role}@example.test", name=f"Test {role}", role="faculty" if role == "deactivated" else role)
        c = TestClient(app)
        assert login(c, email=f"{role}@example.test").status_code == 200
        clients[role] = (c, csrf(c))
    with new_session() as db:
        db.query(m.User).filter_by(email="deactivated@example.test").one().is_active = False
        db.commit()
    url = _url(path)
    expected = RULES[POLICIES[(method, path)]]
    got = {}
    for caller in CALLERS:
        c, headers = clients[caller]
        code = c.request(method, url, headers=headers).status_code
        got[caller] = code if code in (401, 403) else OK
    assert got == expected

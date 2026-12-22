"""Every route has a declared access rule, and the rule is checked by calling the route.

A new route fails test_every_route_has_a_declared_policy until it is added below, so no endpoint ships with access
nobody decided on. PR 3 replaces the role-key rules with per-assessment rules; this table is where that shows."""
import pytest
from fastapi.testclient import TestClient
from starlette.routing import Route

from backend.app.main import app
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.auth_helpers import FACULTY_HEADERS, STUDENT_HEADERS

PUBLIC, FACULTY, STUDENT, SESSION = "public", "faculty key", "student key", "session"
STAFF, ADMIN = "admin or faculty session", "admin session"

POLICIES = {
    ("GET", "/"): PUBLIC,
    ("GET", "/health"): PUBLIC,
    # FastAPI's API documentation; docs/security.md says to block these at the proxy before deployment.
    ("GET", "/openapi.json"): PUBLIC,
    ("GET", "/docs"): PUBLIC,
    ("GET", "/docs/oauth2-redirect"): PUBLIC,
    ("GET", "/redoc"): PUBLIC,
    ("POST", "/auth/login"): PUBLIC,  # checks the password itself
    ("POST", "/auth/logout"): SESSION,
    ("GET", "/auth/me"): SESSION,
    ("POST", "/auth/password"): SESSION,
    ("POST", "/auth/register"): PUBLIC,  # checks the invitation code itself
    ("POST", "/auth/reset-password"): PUBLIC,  # checks the reset code itself
    ("POST", "/auth/invites"): STAFF,
    ("GET", "/auth/invites"): STAFF,
    ("POST", "/auth/invites/{invite_id}/revoke"): STAFF,
    ("GET", "/auth/admin/users"): ADMIN,
    ("POST", "/auth/admin/users/{user_id}/deactivate"): ADMIN,
    ("POST", "/auth/admin/users/{user_id}/activate"): ADMIN,
    ("POST", "/auth/admin/users/{user_id}/reset-code"): ADMIN,
    ("GET", "/students/me/results"): STUDENT,
    **{route: FACULTY for route in [
        ("POST", "/evaluation/evaluate"), ("GET", "/evaluation/trace/{trace_id}"),
        ("POST", "/handwritten/ocr"), ("POST", "/handwritten/segment"), ("POST", "/handwritten/evaluate"),
        ("GET", "/materials/types"), ("POST", "/materials/ingest"), ("POST", "/materials/approve"),
        ("GET", "/materials/status/{assessment_id}"),
        ("POST", "/assessments"), ("GET", "/assessments"), ("GET", "/assessments/{assessment_id}"),
        ("POST", "/assessments/{assessment_id}/documents"),
        ("PATCH", "/assessments/{assessment_id}/subquestions/{subquestion_id}"),
        ("POST", "/assessments/{assessment_id}/approve"), ("POST", "/assessments/{assessment_id}/submissions"),
        ("POST", "/submissions/{submission_id}/process"), ("POST", "/submissions/{submission_id}/confirm-ocr"),
        ("POST", "/submissions/{submission_id}/evaluate"), ("GET", "/submissions/{submission_id}"),
        ("GET", "/submissions/{submission_id}/page/{page}"), ("PATCH", "/responses/{response_id}/text"),
        ("POST", "/responses/{response_id}/review"), ("POST", "/submissions/{submission_id}/publish"),
        ("GET", "/assessments/{assessment_id}/dashboard"), ("GET", "/assessments/{assessment_id}/audit"),
    ]},
}


def registered_routes() -> set:
    api = {(m.upper(), p) for p, ops in app.openapi()["paths"].items() for m in ops}
    plain = {(m, r.path) for r in app.routes if type(r) is Route for m in r.methods if m != "HEAD"}
    return api | plain


def _url(path: str) -> str:
    return (path.replace("{page}", "1").replace("{trace_id}", "some-trace")
            .replace("{assessment_id}", "00000000-0000-0000-0000-000000000001")
            .replace("{subquestion_id}", "00000000-0000-0000-0000-000000000002")
            .replace("{submission_id}", "00000000-0000-0000-0000-000000000003")
            .replace("{response_id}", "00000000-0000-0000-0000-000000000004")
            .replace("{invite_id}", "00000000-0000-0000-0000-000000000005")
            .replace("{user_id}", "00000000-0000-0000-0000-000000000006"))


def test_every_route_has_a_declared_policy():
    assert registered_routes() == set(POLICIES)


def test_no_route_path_starts_with_a_parameter():
    """Such a route could match /auth/..., the one path prefix the key-before-body check lets through."""
    assert not [p for _, p in POLICIES if p.startswith("/{")]
    assert {p for _, p in POLICIES if p.startswith("/auth/")} == {
        "/auth/login", "/auth/logout", "/auth/me", "/auth/password", "/auth/register", "/auth/reset-password",
        "/auth/invites", "/auth/invites/{invite_id}/revoke", "/auth/admin/users",
        "/auth/admin/users/{user_id}/deactivate", "/auth/admin/users/{user_id}/activate",
        "/auth/admin/users/{user_id}/reset-code"}


ROUTES = sorted(POLICIES)


@pytest.mark.parametrize("db_engine", ["sqlite"], indirect=True)
@pytest.mark.parametrize("method,path", ROUTES, ids=[f"{m} {p}" for m, p in ROUTES])
def test_each_route_enforces_its_policy(client, method, path):
    sessions_by_role = {}
    for role in ("admin", "faculty", "student"):
        make_user(email=f"{role}@example.test", name=f"Test {role}", role=role)
        c = TestClient(app)
        assert login(c, email=f"{role}@example.test").status_code == 200
        sessions_by_role[role] = (c, csrf(c))
    url = _url(path)

    def status(c, headers=None):
        return c.request(method, url, headers=headers or {}).status_code

    def as_role(role):
        c, token = sessions_by_role[role]
        return status(c, token)

    anonymous = TestClient(app)
    policy = POLICIES[(method, path)]
    if policy == PUBLIC:
        assert status(anonymous) not in (401, 403)
        return
    assert status(anonymous) == 401
    assert status(anonymous, {"Authorization": "Bearer wrong"}) == 401
    if policy in (SESSION, STAFF, ADMIN):
        assert status(anonymous, FACULTY_HEADERS) == 401  # a role key is no session
        allowed = {SESSION: {"admin", "faculty", "student"}, STAFF: {"admin", "faculty"}, ADMIN: {"admin"}}[policy]
        for role in ("student", "faculty", "admin"):
            if role in allowed:
                assert as_role(role) not in (401, 403), role
            else:
                assert as_role(role) == 403, role
        return
    # A role-key route: no session opens any of them before PR 3.
    for role in ("admin", "faculty", "student"):
        assert as_role(role) == 401, role
    if policy == FACULTY:
        assert status(anonymous, STUDENT_HEADERS) == 401
        assert status(anonymous, FACULTY_HEADERS) not in (401, 403)
    else:
        assert status(anonymous, FACULTY_HEADERS) == 401
        assert status(anonymous, STUDENT_HEADERS) not in (401, 403)

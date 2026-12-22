"""Every route has a declared access rule, and the rule is checked by calling the route.

A new route fails test_every_route_has_a_declared_policy until it is added below, so no endpoint ships with access
nobody decided on. This checks who gets past authentication; which assessment they may then touch is checked in
test_assessment_access.py."""
import pytest
from fastapi.testclient import TestClient
from starlette.routing import Route

from backend.app.main import app
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.auth_helpers import FACULTY_HEADERS, STUDENT_HEADERS

OK = "ok"  # anything but 401 and 403
CALLERS = ("anonymous", "faculty key", "student key", "admin", "faculty", "student")
# For each kind of route, what each kind of caller gets.
RULES = {
    "public": dict.fromkeys(CALLERS, OK),
    "session": {"anonymous": 401, "faculty key": 401, "student key": 401, "admin": OK, "faculty": OK, "student": OK},
    "staff session": {"anonymous": 401, "faculty key": 401, "student key": 401, "admin": OK, "faculty": OK,
                      "student": 403},
    "admin session": {"anonymous": 401, "faculty key": 401, "student key": 401, "admin": OK, "faculty": 403,
                      "student": 403},
    "student": {"anonymous": 401, "faculty key": 401, "student key": OK, "admin": 403, "faculty": 403, "student": OK},
    # Faculty work outside any one assessment's routes, and creating one: the key or a faculty account, not admins.
    "faculty": {"anonymous": 401, "faculty key": OK, "student key": 401, "admin": 403, "faculty": OK, "student": 403},
    # Per-assessment routes: past authentication here; the membership check decides next (404 for non-members).
    "assessment": {"anonymous": 401, "faculty key": OK, "student key": 401, "admin": OK, "faculty": OK,
                   "student": 403},
    # Membership changes: accounts only. The shared key identifies nobody, so it cannot grant access to anyone.
    "members": {"anonymous": 401, "faculty key": 403, "student key": 401, "admin": OK, "faculty": OK, "student": 403},
}

POLICIES = {
    ("GET", "/"): "public",
    ("GET", "/health"): "public",
    # FastAPI's API documentation; docs/security.md says to block these at the proxy before deployment.
    ("GET", "/openapi.json"): "public",
    ("GET", "/docs"): "public",
    ("GET", "/docs/oauth2-redirect"): "public",
    ("GET", "/redoc"): "public",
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
    **{route: "faculty" for route in [
        ("POST", "/evaluation/evaluate"), ("GET", "/evaluation/trace/{trace_id}"),
        ("POST", "/handwritten/ocr"), ("POST", "/handwritten/segment"), ("POST", "/handwritten/evaluate"),
        ("GET", "/materials/types"), ("POST", "/materials/ingest"), ("POST", "/materials/approve"),
        ("GET", "/materials/status/{assessment_id}"), ("POST", "/assessments"),
    ]},
    **{route: "assessment" for route in [
        ("GET", "/assessments"), ("GET", "/assessments/{assessment_id}"),
        ("POST", "/assessments/{assessment_id}/documents"),
        ("PATCH", "/assessments/{assessment_id}/subquestions/{subquestion_id}"),
        ("POST", "/assessments/{assessment_id}/approve"), ("POST", "/assessments/{assessment_id}/submissions"),
        ("POST", "/submissions/{submission_id}/process"), ("POST", "/submissions/{submission_id}/confirm-ocr"),
        ("POST", "/submissions/{submission_id}/evaluate"), ("GET", "/submissions/{submission_id}"),
        ("GET", "/submissions/{submission_id}/page/{page}"), ("PATCH", "/responses/{response_id}/text"),
        ("POST", "/responses/{response_id}/review"), ("POST", "/submissions/{submission_id}/publish"),
        ("GET", "/assessments/{assessment_id}/dashboard"), ("GET", "/assessments/{assessment_id}/audit"),
    ]},
    **{route: "members" for route in [
        ("GET", "/assessments/{assessment_id}/members"), ("POST", "/assessments/{assessment_id}/members"),
        ("DELETE", "/assessments/{assessment_id}/members/{user_id}"),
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
    clients = {"anonymous": (TestClient(app), {}), "faculty key": (TestClient(app), FACULTY_HEADERS),
               "student key": (TestClient(app), STUDENT_HEADERS)}
    for role in ("admin", "faculty", "student"):
        make_user(email=f"{role}@example.test", name=f"Test {role}", role=role)
        c = TestClient(app)
        assert login(c, email=f"{role}@example.test").status_code == 200
        clients[role] = (c, csrf(c))
    url = _url(path)
    expected = RULES[POLICIES[(method, path)]]
    got = {}
    for caller in CALLERS:
        c, headers = clients[caller]
        code = c.request(method, url, headers=headers).status_code
        got[caller] = code if code in (401, 403) else OK
    assert got == expected
    if expected["anonymous"] != OK:
        assert TestClient(app).request(method, url, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_a_session_never_needs_the_role_keys_and_a_cookie_never_upgrades_a_key(client, monkeypatch):
    """Sessions work while the keys are refused (unset or weak); a student key with a faculty cookie is a student."""
    make_user(email="f@example.test", role="faculty")
    c = TestClient(app)
    login(c, email="f@example.test")
    assert c.get("/assessments", headers=STUDENT_HEADERS).status_code == 401
    monkeypatch.delenv("FACULTY_API_KEY")
    assert c.get("/assessments").status_code == 200
    assert c.get("/assessments", headers=FACULTY_HEADERS).status_code == 503

"""The shared role keys are gone: nothing opens a protected route but an individual account's session."""
import importlib
import logging

import pytest

from backend.app import main
from backend.app.api import access, login_throttle
from backend.tests.auth_helpers import OLD_KEY, sign_in
from backend.tests.test_assessment_workflow import F, S, env, setup_assessment  # noqa: F401 (throwaway database)

FACULTY_ROUTES = [("GET", "/assessments"), ("GET", "/materials/types"), ("POST", "/assessments")]
STUDENT_ROUTES = [("GET", "/students/me/results")]


@pytest.fixture()
def keys_still_set(monkeypatch):
    """A deployment whose .env still has the old variables: they must grant nothing."""
    monkeypatch.setenv("FACULTY_API_KEY", OLD_KEY)
    monkeypatch.setenv("STUDENT_API_KEY", OLD_KEY[::-1])


@pytest.mark.parametrize("method,path", FACULTY_ROUTES + STUDENT_ROUTES)
def test_a_role_key_opens_nothing_even_if_still_configured(env, keys_still_set, method, path):  # noqa: F811
    for key in (OLD_KEY, OLD_KEY[::-1]):
        r = env.request(method, path, headers={"Authorization": f"Bearer {key}", "X-Student-Roll": "R001"},
                        json={"subject_code": "X", "subject_name": "X", "title": "X"} if method == "POST" else None)
        assert r.status_code == 401, r.text
        assert r.json()["detail"] == access.KEYS_REMOVED


@pytest.mark.parametrize("method,path", FACULTY_ROUTES + STUDENT_ROUTES)
def test_no_credentials_at_all_is_refused(env, method, path):  # noqa: F811
    assert env.request(method, path).status_code == 401


def test_a_key_next_to_a_session_changes_nothing(env, keys_still_set):  # noqa: F811
    """The session decides; an Authorization header neither adds access nor takes the session's away."""
    aid = setup_assessment(env)
    other = sign_in("faculty")
    assert env.get(f"/assessments/{aid}", headers={**other, "Authorization": f"Bearer {OLD_KEY}"}).status_code == 404
    assert env.get(f"/assessments/{aid}", headers={**F, "Authorization": "Bearer nonsense"}).status_code == 200


def test_reviewer_and_roll_headers_are_ignored(env):  # noqa: F811
    aid = setup_assessment(env)
    env.get(f"/assessments/{aid}", headers={**F, "X-Reviewer": "Somebody Else"})
    audit = env.get(f"/assessments/{aid}/audit", headers={**F, "X-Reviewer": "Somebody Else"}).json()
    assert {row["actor"] for row in audit} == {"Dr. Rao"}
    assert env.get("/students/me/results", headers={**S, "X-Student-Roll": "R999"}).json() == []


def test_cors_no_longer_offers_the_key_headers(env):  # noqa: F811
    r = env.options("/assessments", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
                                             "Access-Control-Request-Headers": "authorization"})
    assert "authorization" not in r.headers.get("access-control-allow-headers", "").lower()


def test_startup_names_leftover_keys_but_never_their_value(keys_still_set, caplog):
    with caplog.at_level(logging.WARNING):
        main.warn_about_removed_keys()
    assert "FACULTY_API_KEY and STUDENT_API_KEY no longer used" in caplog.text
    assert OLD_KEY not in caplog.text and OLD_KEY[::-1] not in caplog.text


def test_startup_is_quiet_without_leftover_keys(monkeypatch, caplog):
    monkeypatch.delenv("FACULTY_API_KEY", raising=False)
    monkeypatch.delenv("STUDENT_API_KEY", raising=False)
    with caplog.at_level(logging.WARNING):
        main.warn_about_removed_keys()
    assert "no longer used" not in caplog.text


def test_the_key_modules_are_gone():
    for name in ("backend.app.api.auth", "backend.app.api.auth_throttle"):
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(name)


def test_one_ipv6_network_counts_as_one_address():
    """Moved here from the removed key throttle: the login limits still group an IPv6 /64."""
    assert login_throttle._network("2001:db8::1") == login_throttle._network("2001:db8::ffff")
    assert login_throttle._network("10.0.0.1") == "10.0.0.1"


def test_logging_is_configured_once_with_a_format(monkeypatch):
    import logging as std
    root = std.getLogger()
    saved, level = root.handlers[:], root.level
    try:
        root.handlers = []
        monkeypatch.setenv("LOG_LEVEL", "warning")
        main.configure_logging()
        assert root.level == std.WARNING and root.handlers[0].formatter._fmt == main.LOG_FORMAT
        main.configure_logging()  # already configured: nothing added
        assert len(root.handlers) == 1
        root.handlers = []
        monkeypatch.setenv("LOG_LEVEL", "LOUD")
        main.configure_logging()
        assert root.level == std.INFO
    finally:
        root.handlers, root.level = saved, level

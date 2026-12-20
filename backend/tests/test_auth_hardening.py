"""Role keys: which ones the server accepts, how they are compared, and how fast wrong ones can be tried."""
import logging
import secrets

import pytest
from fastapi.testclient import TestClient

from backend.app.api import auth, auth_throttle
from backend.app.main import app
from backend.tests.auth_helpers import FACULTY_HEADERS, FACULTY_KEY, STUDENT_HEADERS, STUDENT_KEY, role_keys  # noqa: F401
from backend.tests.test_assessment_workflow import env  # noqa: F401 (throwaway database and role keys)

FACULTY_ROUTE, STUDENT_ROUTE = "/materials/types", "/students/me/results"
LIMIT, WINDOW = auth_throttle.MAX_FAILURES, auth_throttle.WINDOW_SECONDS
WEAK = {
    "short": "Qm7xVb2LkR9s",
    "placeholder": "change-me-Qm7xVb2LkR9sWc4HnZ8pYd3GjT6uEa",
    "role word": "Faculty-Qm7xVb2LkR9sWc4HnZ8pYd3GjT6uEa",
    "one character": "a" * 40,
    "repeated": "Qm7xVb2L" * 5,
    "sequence": "abcdefghijklmnopqrstuvwxyz0123456789",
}


@pytest.fixture()
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(auth_throttle, "_now", lambda: now[0])
    return now


@pytest.fixture()
def api(env):  # noqa: F811
    return client("10.0.0.1")


def client(address: str) -> TestClient:
    return TestClient(app, client=(address, 1))


def wrong(n: int = 0) -> dict:
    return {"Authorization": f"Bearer wrong-{n}", "X-Student-Roll": "R1"}


def use_up_the_limit(api) -> None:
    assert [api.get(FACULTY_ROUTE, headers=wrong(i)).status_code for i in range(LIMIT)] == [401] * LIMIT


# ---------------------------------------------------------------- roles
def test_each_key_opens_only_its_own_role(api):
    assert api.get(FACULTY_ROUTE, headers=FACULTY_HEADERS).status_code == 200
    assert api.get(STUDENT_ROUTE, headers=STUDENT_HEADERS).status_code == 200
    assert api.get(STUDENT_ROUTE, headers={**FACULTY_HEADERS, "X-Student-Roll": "R1"}).status_code == 401
    assert api.get(FACULTY_ROUTE, headers=STUDENT_HEADERS).status_code == 401
    assert api.post("/materials/approve", json={}, headers=STUDENT_HEADERS).status_code == 401


# ---------------------------------------------------------------- keys the server refuses to run with
@pytest.mark.parametrize("name", [auth.FACULTY, auth.STUDENT])
@pytest.mark.parametrize("key", [None, "", "   ", *WEAK.values()], ids=["unset", "empty", "blank", *WEAK])
def test_missing_and_weak_keys_fail_closed(api, monkeypatch, name, key):
    monkeypatch.delenv(name) if key is None else monkeypatch.setenv(name, key)
    for path, headers in ((FACULTY_ROUTE, FACULTY_HEADERS), (STUDENT_ROUTE, STUDENT_HEADERS),
                          (FACULTY_ROUTE, {"Authorization": f"Bearer {key}"})):
        assert api.get(path, headers=headers).status_code == 503
    assert api.get("/health").status_code == 200


@pytest.mark.parametrize("student_key", [FACULTY_KEY, f"  {FACULTY_KEY.upper()} ", FACULTY_KEY[:-1] + "Z", "x9" + FACULTY_KEY[4:]],
                         ids=["identical", "case and spaces", "last character", "prefix"])
def test_identical_and_similar_keys_fail_closed(api, monkeypatch, student_key):
    monkeypatch.setenv(auth.STUDENT, student_key)
    assert api.get(FACULTY_ROUTE, headers=FACULTY_HEADERS).status_code == 503


@pytest.mark.parametrize("generate", [secrets.token_urlsafe, secrets.token_hex])
def test_random_keys_are_accepted(monkeypatch, generate):
    monkeypatch.setattr(auth, "GUESSABLE_WORDS", ())  # could appear by chance, about once in 100,000 pairs
    for _ in range(300):
        assert auth._problems.__wrapped__(generate(32), generate(32)) == ()


def test_startup_names_the_problem_but_not_the_key(api, monkeypatch, caplog):
    monkeypatch.setenv(auth.FACULTY, WEAK["role word"])
    monkeypatch.setenv(auth.STUDENT, WEAK["short"])
    with caplog.at_level(logging.ERROR):
        auth.log_configuration_problems()
    assert "FACULTY_API_KEY contains a guessable word" in caplog.text and "STUDENT_API_KEY is shorter" in caplog.text
    shown = caplog.text + api.get(FACULTY_ROUTE, headers=FACULTY_HEADERS).text
    assert WEAK["role word"] not in shown and WEAK["short"] not in shown


def test_startup_runs_the_check(monkeypatch):
    called = []
    monkeypatch.setattr(auth, "log_configuration_problems", lambda: called.append(1))
    monkeypatch.setattr("backend.app.main.release_interrupted_evaluations", lambda: None)
    monkeypatch.setattr("backend.app.main.release_interrupted_processing", lambda: None)
    with TestClient(app):
        assert called


def test_startup_says_nothing_about_good_keys(role_keys, caplog):  # noqa: F811
    auth.log_configuration_problems()
    assert not caplog.records


# ---------------------------------------------------------------- comparison
def test_spaces_around_keys_do_not_matter(api, monkeypatch):
    monkeypatch.setenv(auth.FACULTY, f"  {FACULTY_KEY}\n")
    monkeypatch.setenv(auth.STUDENT, f"{STUDENT_KEY} ")
    assert api.get(FACULTY_ROUTE, headers={"Authorization": f"Bearer   {FACULTY_KEY}  "}).status_code == 200
    assert api.get(STUDENT_ROUTE, headers=STUDENT_HEADERS).status_code == 200


@pytest.mark.parametrize("value", [FACULTY_KEY, f"Basic {FACULTY_KEY}", f'Bearer "{FACULTY_KEY}"', "Bearer", "Bearer  ",
                                   f"Bearer {FACULTY_KEY.lower()}", f"Bearer {FACULTY_KEY[:-1]}"])
def test_anything_but_the_exact_bearer_key_is_refused(api, value):
    assert api.get(FACULTY_ROUTE, headers={"Authorization": value}).status_code == 401


def test_keys_are_compared_in_constant_time(api, monkeypatch):
    compared = []
    real = auth.hmac.compare_digest
    monkeypatch.setattr(auth.hmac, "compare_digest", lambda a, b: compared.append(1) or real(a, b))
    api.get(FACULTY_ROUTE, headers=wrong())
    assert len(compared) == 2  # both role keys, whichever matches


# ---------------------------------------------------------------- rate limit
def test_wrong_keys_are_limited_and_the_limit_clears_by_itself(api, clock):
    use_up_the_limit(api)
    refused = api.get(FACULTY_ROUTE, headers=wrong())
    assert refused.status_code == 429 and refused.headers["retry-after"] == str(WINDOW)
    assert f"Try again in {WINDOW} seconds" in refused.json()["detail"]
    assert api.get(STUDENT_ROUTE, headers=wrong()).status_code == 429  # one limit for both roles
    assert api.post("/materials/approve", json={}, headers=wrong()).headers["retry-after"] == str(WINDOW)  # middleware
    clock[0] += WINDOW - 1
    assert api.get(FACULTY_ROUTE, headers=wrong()).status_code == 429  # waiting time is not extended by trying
    clock[0] += 1
    assert api.get(FACULTY_ROUTE, headers=FACULTY_HEADERS).status_code == 200


def test_a_correct_guess_is_not_revealed_while_limited(api, clock):
    use_up_the_limit(api)
    assert api.get(FACULTY_ROUTE, headers=FACULTY_HEADERS).status_code == 429


def test_someone_already_connected_is_not_locked_out_by_others(api, clock):
    assert api.get(FACULTY_ROUTE, headers=FACULTY_HEADERS).status_code == 200
    use_up_the_limit(api)
    assert api.get(FACULTY_ROUTE, headers=FACULTY_HEADERS).status_code == 200
    assert api.get(FACULTY_ROUTE, headers=wrong()).status_code == 429
    assert api.get(STUDENT_ROUTE, headers=STUDENT_HEADERS).status_code == 429  # only the role that had connected


def test_a_student_key_does_not_reset_the_count(api, clock):
    for i in range(LIMIT):
        assert api.get(FACULTY_ROUTE, headers=wrong(i)).status_code == 401
        assert api.get(STUDENT_ROUTE, headers=STUDENT_HEADERS).status_code == 200
    assert api.get(FACULTY_ROUTE, headers=wrong()).status_code == 429


def test_only_wrong_keys_count(api, clock):
    for _ in range(LIMIT * 2):
        assert api.get(FACULTY_ROUTE).status_code == 401  # no key
        assert api.get(FACULTY_ROUTE, headers=STUDENT_HEADERS).status_code == 401  # a real key on the wrong page
    assert api.get(FACULTY_ROUTE, headers=FACULTY_HEADERS).status_code == 200


def test_other_addresses_and_public_routes_are_not_affected(api, clock):
    use_up_the_limit(api)
    assert client("10.0.0.2").get(FACULTY_ROUTE, headers=FACULTY_HEADERS).status_code == 200
    assert api.get("/health", headers=wrong()).status_code == 200


def test_one_ipv6_network_counts_as_one_address(role_keys, clock):  # noqa: F811
    for i in range(LIMIT):
        assert client(f"2001:db8:0:1::{i:x}").get(FACULTY_ROUTE, headers=wrong(i)).status_code == 401
    assert client("2001:db8:0:1::ffff").get(FACULTY_ROUTE, headers=wrong()).status_code == 429
    assert client("2001:db8:0:2::1").get(FACULTY_ROUTE, headers=wrong()).status_code == 401


def test_memory_is_bounded(clock, monkeypatch):
    monkeypatch.setattr(auth_throttle, "MAX_ENTRIES", 50)
    for i in range(200):
        auth_throttle.check(f"10.0.1.{i}", auth.FACULTY, valid=False, guess=True)
        auth_throttle.check(f"10.0.1.{i}", auth.FACULTY, valid=True, guess=False)
    assert len(auth_throttle._failures) == len(auth_throttle._trusted) == 50

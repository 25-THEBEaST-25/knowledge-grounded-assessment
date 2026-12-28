"""One account can start only so much expensive work an hour (backend/app/usage_limits.py). Uses the world of
test_assessment_access: Alice owns X, Bob owns Y, Sam is a student of X."""
import uuid

import pytest

from backend.app import usage_limits
from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import world  # noqa: F401
from backend.tests.test_student_portal import open_x, upload


def _posts() -> dict:
    """path with every id replaced -> its description, for each POST route"""
    return {"/".join("x" if part.startswith("{") else part for part in path.split("/")): ops["post"]
            for path, ops in app.openapi()["paths"].items() if "post" in ops}


def test_every_listed_route_exists():
    for pattern in usage_limits.HEAVY:
        assert any(pattern.fullmatch(path) for path in _posts()), pattern.pattern


def test_every_route_that_takes_a_file_or_starts_background_work_is_limited():
    heavy = [path for path, op in _posts().items()
             if "multipart/form-data" in op.get("requestBody", {}).get("content", {}) or "202" in op["responses"]]
    assert len(heavy) >= 8  # the search itself works
    for path in heavy:
        assert usage_limits.is_heavy("POST", path), f"{path} is not counted"


def sheets(aid):
    with new_session() as db:
        return db.query(m.Submission).filter_by(assessment_id=uuid.UUID(aid)).count()


def send(who, aid, roll, seed):
    return who.post(f"/assessments/{aid}/submissions", data={"roll_no": roll}, files={"file": ("a.png", png(seed))})


def test_an_account_over_its_limit_is_refused_and_others_are_not(world, monkeypatch):
    w, x = world, world["X"]["id"]
    usage_limits.reset()
    monkeypatch.setenv("HEAVY_REQUESTS_PER_HOUR", "2")
    assert send(w["alice"], x, "R050", 1).status_code == 201
    assert send(w["alice"], x, "R051", 2).status_code == 201
    before = sheets(x)
    r = send(w["alice"], x, "R052", 3)
    assert r.status_code == 429 and "Nothing was changed" in r.json()["detail"]
    assert 0 < int(r.headers["Retry-After"]) <= usage_limits.WINDOW
    assert sheets(x) == before
    assert w["alice"].get(f"/assessments/{x}").status_code == 200  # reading and other work go on
    assert w["alice"].post("/assessments", json={"subject_code": "S", "subject_name": "S", "title": "T"}).status_code == 201
    assert send(w["bob"], w["Y"]["id"], "R060", 4).status_code == 201  # not a limit for everybody


def test_the_limit_ends_after_an_hour(world, monkeypatch):
    w, x = world, world["X"]["id"]
    usage_limits.reset()
    monkeypatch.setenv("HEAVY_REQUESTS_PER_HOUR", "1")
    now = usage_limits.time.monotonic()
    monkeypatch.setattr(usage_limits.time, "monotonic", lambda: now)
    assert send(w["alice"], x, "R050", 1).status_code == 201
    assert send(w["alice"], x, "R051", 2).status_code == 429
    monkeypatch.setattr(usage_limits.time, "monotonic", lambda: now + usage_limits.WINDOW + 1)
    assert send(w["alice"], x, "R051", 2).status_code == 201


def test_students_have_their_own_limit(world, monkeypatch):
    w, x = world, world["X"]["id"]
    open_x(w)
    usage_limits.reset()
    monkeypatch.setenv("STUDENT_UPLOADS_PER_HOUR", "1")
    first = upload(w["sam"], x)
    assert first.status_code != 429
    r = upload(w["sam"], x)
    assert r.status_code == 429
    assert w["sam"].get("/students/me/results").status_code == 200


@pytest.mark.parametrize("value", ["", "many", "0", "-5", "1.5"])
def test_an_unusable_setting_does_not_switch_the_limit_off(monkeypatch, value):
    monkeypatch.setenv("HEAVY_REQUESTS_PER_HOUR", value)
    assert usage_limits.limit_for("faculty") == usage_limits.DEFAULTS["HEAVY_REQUESTS_PER_HOUR"]


def test_a_class_of_sixty_fits():
    """Upload, read and evaluate a sheet for each student, and do it all a second time."""
    assert usage_limits.DEFAULTS["HEAVY_REQUESTS_PER_HOUR"] >= 60 * 3 * 2

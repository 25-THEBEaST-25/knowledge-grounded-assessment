"""Regression tests: reprocessing a submission that faculty have already reviewed must be refused by the
API itself, before any background work is scheduled, and must leave every existing record untouched.

Bug: POST /submissions/{id}/process returned 202 ACCEPTED (also with sync=true) while the background task
raised "Cannot reprocess: faculty review already exists" and only logged it, so faculty saw no explanation."""
import uuid

import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import ocr_service
from backend.tests.assessment_helpers import GOOD_SHEET, FakeOCR
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401  (env is a fixture)


class CountingOCR(FakeOCR):
    def __init__(self, text):
        super().__init__(text)
        self.calls = 0

    def extract(self, image_bytes):
        self.calls += 1
        return super().extract(image_bytes)


@pytest.fixture()
def scheduled(monkeypatch):
    """Records every background task FastAPI is asked to schedule."""
    tasks = []
    original = BackgroundTasks.add_task

    def add_task(self, func, *a, **kw):
        tasks.append(func.__name__)
        return original(self, func, *a, **kw)

    monkeypatch.setattr(BackgroundTasks, "add_task", add_task)
    return tasks


def _reviewed_submission(c):
    aid = setup_assessment(c)
    sid = submit(c, aid)
    d = run(c, sid)  # process -> confirm OCR -> evaluate
    rid = d["responses"][0]["id"]
    assert c.post(f"/responses/{rid}/review", json={"action": "ACCEPT"}, headers=F).status_code == 200
    return sid


def _snapshot(c, sid):
    view = c.get(f"/submissions/{sid}", headers=F).json()
    with new_session() as db:
        s = db.get(m.Submission, uuid.UUID(sid))
        return {
            "status": view["status"],
            "ocr_review_confirmed": view["ocr_review_confirmed"],
            "responses": sorted((r["id"], r["student_text"]) for r in view["responses"]),
            "plans": sorted((r["id"], r["plan"]["status"]) for r in view["responses"]),
            "reviews": sorted(str(h.id) for h in db.query(m.HumanReview).join(m.StudentResponse)
                              .filter(m.StudentResponse.submission_id == s.id)),
            "result": view["result"],
        }


@pytest.mark.parametrize("params", [{"force": "true"}, {"force": "true", "sync": "true"}],
                         ids=["background", "sync"])
def test_reprocessing_a_reviewed_submission_is_refused_immediately(env, scheduled, params):
    sid = _reviewed_submission(env)
    before = _snapshot(env, sid)
    ocr = CountingOCR(GOOD_SHEET)
    ocr_service.set_ocr_backend(ocr)
    ocr_service.clear_ocr_cache()
    scheduled.clear()

    r = TestClient(app, raise_server_exceptions=False).post(
        f"/submissions/{sid}/process", params=params, headers=F)

    assert r.status_code == 409, r.text
    assert "already reviewed" in r.json()["detail"]
    assert scheduled == []  # nothing queued in the background
    assert ocr.calls == 0
    assert _snapshot(env, sid) == before  # responses, plans, reviews and marks unchanged


def test_unforced_process_on_a_reviewed_submission_stays_a_harmless_no_op(env, scheduled):
    # Without force, processing an already-extracted submission is an idempotent skip, not a reprocess.
    sid = _reviewed_submission(env)
    before = _snapshot(env, sid)

    r = env.post(f"/submissions/{sid}/process", headers=F)

    assert r.status_code == 202
    assert _snapshot(env, sid) == before


def test_eligible_submission_is_still_processed_in_the_background(env, scheduled):
    aid = setup_assessment(env)
    sid = submit(env, aid)

    r = env.post(f"/submissions/{sid}/process", headers=F)

    assert r.status_code == 202 and r.json()["status"] == "ACCEPTED"
    assert scheduled == ["_bg_process_and_evaluate"]
    view = env.get(f"/submissions/{sid}", headers=F).json()
    assert view["status"] == "NEEDS_REVIEW" and view["responses"]
    assert view["ocr_review_confirmed"] is False  # extraction still waits for faculty confirmation


def test_forced_reprocess_without_reviews_still_replaces_extraction(env):
    aid = setup_assessment(env)
    sid = submit(env, aid)
    first = run(env, sid)  # evaluated, but nobody has reviewed anything

    r = env.post(f"/submissions/{sid}/process", params={"force": "true", "sync": "true"}, headers=F)

    assert r.status_code == 202, r.text
    view = env.get(f"/submissions/{sid}", headers=F).json()
    assert view["status"] == "NEEDS_REVIEW"
    assert {x["id"] for x in view["responses"]}.isdisjoint({x["id"] for x in first["responses"]})
    assert view["ocr_review_confirmed"] is False  # re-extracted text must be confirmed again
    assert env.post(f"/submissions/{sid}/evaluate", headers=F).status_code == 422

"""Processing an answer sheet whose stored file is missing fails visibly (FAILED + clear error + audit) without
deleting existing responses/results; the review page returns 404 instead of 500; once the file is back,
processing works again."""
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import storage
from backend.app.services.submission_service import MISSING_FILE_ERROR
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401 (env is a fixture)


def _state(sid):
    with new_session() as db:
        s = db.get(m.Submission, uuid.UUID(sid))
        return {"status": s.status, "error": s.error,
                "responses": sorted(str(r.id) for r in db.query(m.StudentResponse).filter_by(submission_id=s.id)),
                "results": db.query(m.AssessmentResult).filter_by(submission_id=s.id).count(),
                "failed_audit": db.query(m.AuditLog).filter_by(action="submission.failed", entity_id=sid).count()}


def _path(sid):
    with new_session() as db:
        return storage.root() / db.get(m.Submission, uuid.UUID(sid)).storage_path


def _process(c, sid, **q):
    return c.post(f"/submissions/{sid}/process", params={"sync": "true", **q}, headers=F)


@pytest.fixture()
def uploaded(env):
    aid = setup_assessment(env)
    return aid, submit(env, aid, seed=1)


def test_normal_processing_is_unchanged(env, uploaded):
    _, sid = uploaded

    assert _process(env, sid).status_code == 202
    s = _state(sid)
    assert s["status"] == "NEEDS_REVIEW" and s["error"] is None and s["responses"] and s["failed_audit"] == 0
    assert env.get(f"/submissions/{sid}/page/1", headers=F).status_code == 200


def test_missing_file_on_first_processing_marks_failed(env, uploaded):
    _, sid = uploaded
    _path(sid).unlink()

    assert _process(env, sid).status_code == 202
    s = _state(sid)
    assert s["status"] == "FAILED" and s["error"] == MISSING_FILE_ERROR
    assert s["responses"] == [] and s["failed_audit"] == 1


def test_missing_file_on_forced_reprocess_keeps_existing_records(env, uploaded):
    _, sid = uploaded
    run(env, sid)  # extracted + evaluated: has responses and a result
    before = _state(sid)
    assert before["responses"] and before["results"]
    _path(sid).unlink()

    assert _process(env, sid, force="true").status_code == 202
    after = _state(sid)
    assert after["status"] == "FAILED" and after["error"] == MISSING_FILE_ERROR
    assert after["responses"] == before["responses"]  # same rows, nothing deleted
    assert after["results"] == before["results"] and after["failed_audit"] == 1


def test_review_page_for_missing_file_is_404(env, uploaded):
    _, sid = uploaded
    _path(sid).unlink()

    r = env.get(f"/submissions/{sid}/page/1", headers=F)

    assert r.status_code == 404 and r.json()["detail"] == MISSING_FILE_ERROR


def test_invalid_storage_path_fails_safely(env, uploaded):
    _, sid = uploaded
    with new_session() as db:  # simulate a tampered/corrupt storage_path
        db.get(m.Submission, uuid.UUID(sid)).storage_path = "../escaped.png"
        db.commit()

    assert _process(env, sid).status_code == 202
    assert _state(sid)["status"] == "FAILED" and _state(sid)["error"] == "Answer sheet storage path is invalid."
    assert env.get(f"/submissions/{sid}/page/1", headers=F).status_code == 422


def test_processing_recovers_once_file_is_back(env, uploaded):
    _, sid = uploaded
    path = _path(sid)
    path.unlink()
    _process(env, sid)
    assert _state(sid)["status"] == "FAILED"

    path.write_bytes(png(1))  # stands in for the re-upload restore (fix/restore-missing-answer-sheet-upload)
    assert _process(env, sid).status_code == 202  # FAILED may be retried without force

    s = _state(sid)
    assert s["status"] == "NEEDS_REVIEW" and s["error"] is None and s["responses"]
    assert env.get(f"/submissions/{sid}/page/1", headers=F).status_code == 200

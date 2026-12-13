"""Re-uploading an identical answer sheet whose stored file went missing restores the file in place
(same submission and records); an intact duplicate is still a no-op; a failed restore changes nothing."""
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import storage
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401 (env is a fixture)


def _sub(sid):
    with new_session() as db:
        s = db.get(m.Submission, uuid.UUID(sid))
        return {c: getattr(s, c) for c in ("id", "assessment_id", "student_id", "filename", "file_sha256",
                                           "storage_path", "status", "ocr_confidence", "error")}


def _counts(sid):
    with new_session() as db:
        return {"submissions": db.query(m.Submission).count(),
                "responses": db.query(m.StudentResponse).filter_by(submission_id=uuid.UUID(sid)).count(),
                "results": db.query(m.AssessmentResult).filter_by(submission_id=uuid.UUID(sid)).count(),
                "restored_audit": db.query(m.AuditLog).filter_by(action="submission.file_restored").count()}


def _reupload(c, aid, name="sheet-again.png"):
    return c.post(f"/assessments/{aid}/submissions", data={"roll_no": "R001", "student_name": "Asha"},
                  files={"file": (name, png(1))}, headers=F)


@pytest.fixture()
def evaluated(env):
    """An answer sheet that has been processed and evaluated, so it has responses and a result."""
    aid = setup_assessment(env)
    sid = submit(env, aid, seed=1)
    run(env, sid)
    return aid, sid


def test_duplicate_with_file_present_is_unchanged(env, evaluated, monkeypatch):
    aid, sid = evaluated
    before, counts = _sub(sid), _counts(sid)
    monkeypatch.setattr(storage, "restore", lambda *a: (_ for _ in ()).throw(AssertionError("must not write")))

    r = _reupload(env, aid)

    assert r.status_code == 201
    assert r.json() == {"submission_id": sid, "duplicate": True, "status": before["status"], "restored": False}
    assert _sub(sid) == before and _counts(sid) == counts


def test_duplicate_with_missing_file_restores_it_in_place(env, evaluated):
    aid, sid = evaluated
    before, counts = _sub(sid), _counts(sid)
    (storage.root() / before["storage_path"]).unlink()

    r = _reupload(env, aid, name="renamed.png")

    assert r.status_code == 201
    assert r.json() == {"submission_id": sid, "duplicate": True, "status": before["status"], "restored": True}
    assert _sub(sid) == before  # same id, filename, path, status -- nothing re-processed
    assert _counts(sid) == {**counts, "restored_audit": 1}  # responses/results kept, no new submission
    assert storage.read(before["storage_path"]) == png(1)
    assert env.get(f"/submissions/{sid}/page/1", headers=F).status_code == 200  # review page works again


def test_failed_restore_changes_nothing(env, evaluated, monkeypatch):
    aid, sid = evaluated
    before, counts = _sub(sid), _counts(sid)
    full = storage.root() / before["storage_path"]
    full.unlink()

    def disk_full(src, dst):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(storage.os, "replace", disk_full)

    r = _reupload(env, aid)

    assert r.status_code == 422
    assert "could not be restored" in r.json()["detail"]
    assert _sub(sid) == before and _counts(sid) == counts
    assert not full.exists() and not list(full.parent.glob("*.tmp"))  # no partial or temp file left


def test_stored_path_outside_storage_is_refused(env, evaluated):
    aid, sid = evaluated
    with new_session() as db:  # simulate a tampered/corrupt storage_path
        db.get(m.Submission, uuid.UUID(sid)).storage_path = "../escaped.png"
        db.commit()
    before, counts = _sub(sid), _counts(sid)

    r = _reupload(env, aid)

    assert r.status_code == 422
    assert not (storage.root().parent / "escaped.png").exists()
    assert _sub(sid) == before and _counts(sid) == counts

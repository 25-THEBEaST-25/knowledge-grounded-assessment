"""Re-uploading an identical document whose stored file went missing restores the file in place
(same document row, id and metadata); an intact duplicate is still a no-op; a failed restore changes nothing."""
import uuid

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import storage
from backend.tests.assessment_helpers import REFERENCE
from backend.tests.test_assessment_workflow import F, env, setup_assessment  # noqa: F401 (env is a fixture)


def _doc(aid, kind="reference"):
    with new_session() as db:
        d = db.query(m.Document).filter_by(assessment_id=uuid.UUID(aid), kind=kind).one()
        return {c: getattr(d, c) for c in ("id", "filename", "sha256", "size_bytes", "storage_path", "approved",
                                           "version", "index_status")}


def _count(model, **kw):
    with new_session() as db:
        return db.query(model).filter_by(**kw).count()


def _upload(c, aid, name="ref-again.txt"):
    return c.post(f"/assessments/{aid}/documents", data={"kind": "reference"}, files={"file": (name, REFERENCE)}, headers=F)


def test_duplicate_with_file_present_is_unchanged(env, monkeypatch):
    aid = setup_assessment(env, approve=False)
    before, docs = _doc(aid), _count(m.Document)
    monkeypatch.setattr(storage, "restore", lambda *a: (_ for _ in ()).throw(AssertionError("must not write")))

    r = _upload(env, aid)

    assert r.status_code == 201
    assert r.json() == {"document_id": str(before["id"]), "duplicate": True, "items": 0, "restored": False}
    assert _doc(aid) == before and _count(m.Document) == docs


def test_duplicate_with_missing_file_restores_it_in_place(env):
    aid = setup_assessment(env, approve=False)
    before, docs = _doc(aid), _count(m.Document)
    (storage.root() / before["storage_path"]).unlink()

    r = _upload(env, aid, name="renamed-on-my-laptop.txt")

    assert r.status_code == 201
    assert r.json() == {"document_id": str(before["id"]), "duplicate": True, "items": 0, "restored": True}
    assert _doc(aid) == before and _count(m.Document) == docs  # same row, id, filename, path, version
    assert storage.read(before["storage_path"]) == REFERENCE
    assert _count(m.AuditLog, action="document.file_restored", entity_id=str(before["id"])) == 1
    assert env.post(f"/assessments/{aid}/approve", headers=F).status_code == 200  # the bug-5 dead end is gone


def test_failed_restore_changes_nothing(env, monkeypatch):
    aid = setup_assessment(env, approve=False)
    before, docs = _doc(aid), _count(m.Document)
    full = storage.root() / before["storage_path"]
    full.unlink()

    def disk_full(src, dst):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(storage.os, "replace", disk_full)

    r = _upload(env, aid)

    assert r.status_code == 422
    assert "could not be restored" in r.json()["detail"]
    assert _doc(aid) == before and _count(m.Document) == docs
    assert not full.exists() and not list(full.parent.glob("*.tmp"))  # no partial or temp file left
    assert _count(m.AuditLog, action="document.file_restored") == 0


def test_restore_refuses_paths_outside_storage(env):
    import pytest
    with pytest.raises(ValueError):
        storage.restore("../escape.txt", b"x")


def test_stored_path_outside_storage_is_refused(env):
    aid = setup_assessment(env, approve=False)
    with new_session() as db:  # simulate a tampered/corrupt storage_path
        db.query(m.Document).filter_by(assessment_id=uuid.UUID(aid), kind="reference").one().storage_path = "../escaped.txt"
        db.commit()
    before, docs = _doc(aid), _count(m.Document)

    r = _upload(env, aid)

    assert r.status_code == 422  # controlled error, not a 500
    assert "could not be restored" in r.json()["detail"]
    assert not (storage.root().parent / "escaped.txt").exists()  # nothing written outside storage
    assert _doc(aid) == before and _count(m.Document) == docs
    assert _count(m.AuditLog, action="document.file_restored") == 0

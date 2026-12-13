"""Approving an assessment whose reference material can't be read must fail loudly (422) and approve
nothing -- not silently skip the document (no vector store) or crash with a 500 (vector store on)."""
import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import materials_service, rag_service, storage
from backend.app.services.knowledge_repository import get_knowledge_repository, reset_knowledge_repository
from backend.app.services.ocr_service import OCRUnavailableError
from backend.tests.test_assessment_workflow import F, env, setup_assessment  # noqa: F401 (env is a fixture)


@pytest.fixture(autouse=True)
def fresh_repository():
    reset_knowledge_repository()
    yield
    reset_knowledge_repository()


def _reference_doc(aid):
    with new_session() as db:
        return db.query(m.Document).filter_by(assessment_id=aid, kind="reference").one()


def _break_by_deleting_file(aid, monkeypatch):
    (storage.root() / _reference_doc(aid).storage_path).unlink()


def _break_by_ocr_outage(aid, monkeypatch):
    real = materials_service.extract_material_text

    def extract(filename, content):
        if filename == "ref.txt":
            raise OCRUnavailableError("PaddleOCR is not installed")
        return real(filename, content)
    monkeypatch.setattr(materials_service, "extract_material_text", extract)


def _state(aid):
    with new_session() as db:
        a = db.get(m.Assessment, aid)
        return {
            "status": a.status,
            "approved_docs": db.query(m.Document).filter_by(assessment_id=aid, approved=True).count(),
            "approved_subqs": db.query(m.SubQuestion).join(m.Question)
                               .filter(m.Question.assessment_id == aid, m.SubQuestion.approved.is_(True)).count(),
            "approved_audit": db.query(m.AuditLog).filter_by(action="assessment.approved", entity_id=str(aid)).count(),
        }


@pytest.mark.parametrize("break_reference", [_break_by_deleting_file, _break_by_ocr_outage], ids=["file-missing", "ocr-down"])
@pytest.mark.parametrize("vector_store", [True, False], ids=["qdrant", "no-qdrant"])
def test_unreadable_reference_fails_approval_and_approves_nothing(env, monkeypatch, break_reference, vector_store):
    import uuid
    aid = setup_assessment(env, approve=False)
    if not vector_store:
        rag_service.set_rag(None)
    break_reference(uuid.UUID(aid), monkeypatch)

    r = env.post(f"/assessments/{aid}/approve", headers=F)

    assert r.status_code == 422
    assert "ref.txt" in r.json()["detail"] and "Nothing was approved" in r.json()["detail"]
    assert _state(uuid.UUID(aid)) == {"status": "DRAFT", "approved_docs": 0, "approved_subqs": 0, "approved_audit": 0}
    assert get_knowledge_repository().retrieve_by_assessment(aid) == []  # nothing registered for legacy retrieval


def test_successful_approval_registers_reference_once(env, monkeypatch):
    calls = []
    real = materials_service.extract_material_text
    monkeypatch.setattr(materials_service, "extract_material_text",
                        lambda name, content: calls.append(name) or real(name, content))
    aid = setup_assessment(env, approve=False)
    calls.clear()  # ignore extraction done at upload time

    r = env.post(f"/assessments/{aid}/approve", headers=F)

    assert r.status_code == 200 and r.json()["rag"]["status"] == "INDEXED"
    assert calls == ["ref.txt"]  # read once, shared by the knowledge repository and the vector index
    detail = env.get(f"/assessments/{aid}", headers=F).json()
    assert detail["status"] == "MATERIALS_APPROVED"
    assert all(d["approved"] and d["index_status"] == "INDEXED" for d in detail["documents"])
    kinds = {k.metadata.document_type for k in get_knowledge_repository().retrieve_by_assessment(aid)}
    assert "reference" in kinds


def test_approval_succeeds_once_the_reference_is_readable_again(env, monkeypatch):
    import uuid
    aid = setup_assessment(env, approve=False)
    real = materials_service.extract_material_text
    _break_by_ocr_outage(uuid.UUID(aid), monkeypatch)
    assert env.post(f"/assessments/{aid}/approve", headers=F).status_code == 422
    monkeypatch.setattr(materials_service, "extract_material_text", real)  # OCR is back
    r = env.post(f"/assessments/{aid}/approve", headers=F)
    assert r.status_code == 200 and r.json()["rag"]["status"] == "INDEXED"
    assert _state(uuid.UUID(aid))["status"] == "MATERIALS_APPROVED"

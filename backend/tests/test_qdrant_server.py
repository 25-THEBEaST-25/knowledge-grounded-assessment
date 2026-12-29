"""The search index on a real Qdrant server. Skipped unless SNAPTIX_TEST_QDRANT_URL names one; GitHub starts one for the
workflow real-services.yml. Everything happens in collections made here and deleted afterwards."""
import os
import threading
import uuid

import pytest
from qdrant_client import QdrantClient
from sqlalchemy import create_engine

from backend.app.db import models as m
from backend.app.db.session import new_session, set_engine
from backend.app.services import materials_service as mat
from backend.app.services import rag_service
from backend.scripts import check_services
from backend.scripts.demo_seed import DOCS

URL = os.getenv("SNAPTIX_TEST_QDRANT_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set SNAPTIX_TEST_QDRANT_URL to a Qdrant server")


@pytest.fixture
def rag(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}", connect_args={"check_same_thread": False})
    set_engine(engine)
    m.Base.metadata.create_all(engine)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    rag = rag_service.RAG(client=QdrantClient(url=URL, timeout=30), embedder=check_services._WordVectors(),
                          collection=f"snaptix_test_{uuid.uuid4().hex}")
    rag_service.set_rag(rag)
    yield rag
    rag_service.set_rag(None)
    rag.client.delete_collection(rag.collection)
    engine.dispose()


def assessment(title: str, notes: str = "") -> uuid.UUID:
    with new_session() as db:
        a = mat.create_assessment(db, subject_code="S", subject_name="S", title=title, actor="t")
        for kind, (name, text) in DOCS.items():
            mat.add_document(db, a, kind, name, (notes or text if kind == "reference" else text).encode(), "t")
        db.commit()
        return a.id


def approve(assessment_id) -> dict:
    with new_session() as db:
        out, _ = mat.approve_assessment(db, db.get(m.Assessment, assessment_id), "t")
        db.commit()
        return out["rag"]


def stored(rag, assessment_id) -> list:
    points, _ = rag.client.scroll(rag.collection, scroll_filter=rag_service._assessment_filter(str(assessment_id)), limit=10_000)
    return [p.payload["text"] for p in points]


def test_the_whole_check(monkeypatch, capsys, rag):
    rag_service.set_rag(None)
    monkeypatch.setenv("QDRANT_URL", URL)
    assert check_services.main(["--only", "qdrant"]) == 0, capsys.readouterr().out


def test_notes_of_hundreds_of_passages(rag):
    a = assessment("Long", " ".join(f"Fact{i} about networks and protocols." for i in range(8000)))
    out = approve(a)
    assert out["status"] == "INDEXED" and out["chunks"] > 3 * rag_service.UPSERT_BATCH
    assert len(stored(rag, a)) == out["chunks"]
    found = rag_service.retrieve(rag, str(a), "Q1a", "Fact7999")
    assert found.status == "USED"


def test_a_corrected_model_answer_replaces_the_earlier_one(rag):
    a, other = assessment("A"), assessment("B")
    approve(a), approve(other)
    before = stored(rag, other)
    with new_session() as db:
        sq = db.query(m.SubQuestion).join(m.Question).filter(m.Question.assessment_id == a, m.SubQuestion.full_id == "Q1b").one()
        mat.edit_subquestion(db, sq, text=None, max_marks=None, model_answer="A corrected model answer about buffers.", criteria=None, actor="t")
        db.commit()
    approve(a)
    now = stored(rag, a)
    assert any("corrected model answer" in t for t in now) and not any("in flight before an acknowledgement" in t for t in now)
    assert sorted(stored(rag, other)) == sorted(before)


def test_first_approvals_at_the_same_moment(rag):
    ids, outs = [assessment(f"T{i}") for i in range(4)], []
    threads = [threading.Thread(target=lambda i=i: outs.append(approve(i)["status"])) for i in ids]
    [t.start() for t in threads], [t.join() for t in threads]
    assert outs == ["INDEXED"] * 4 and all(stored(rag, i) for i in ids)


def test_an_embedding_model_with_another_length_is_reported(rag):
    a = assessment("A")
    approve(a)
    before = sorted(stored(rag, a))

    class Longer:
        def embed(self, texts):
            return [[1.0] * 300 for _ in texts]
    rag.embedder = Longer()
    out = approve(a)
    assert out["status"] == "UNAVAILABLE" and "length 256" in out["detail"] and "makes 300" in out["detail"]
    assert sorted(stored(rag, a)) == before


def test_a_server_that_is_not_there(rag):
    a = assessment("A")
    rag_service.set_rag(rag_service.RAG(client=QdrantClient(url="http://127.0.0.1:9", timeout=3, check_compatibility=False),
                                        embedder=rag.embedder, collection=rag.collection))
    out = approve(a)
    assert out["status"] == "UNAVAILABLE" and "Vector store unavailable" in out["detail"]
    rag_service.set_rag(rag)
    approve(a)  # the fixture deletes the collection

"""Regression tests for the defects that the release fixes on top of the question numbers: the search index, evaluations that
break off, files that can never be read, transparent pictures, and what the log and /docs give away. The AI and embeddings are
test doubles. The same tests stand in the later pull requests under their own headings."""
import io
import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from qdrant_client import QdrantClient
from sqlalchemy.exc import IntegrityError

from backend.app.db import models as m
from backend.app.db import session as db_session
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import evaluation_service, ocr_service, orchestrator_service, rag_service, review_service, text_evaluator
from backend.app.services.ocr_service import decode_image
from backend.app.services.rag_service import RAG, ChunkRecord
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401
from backend.tests.assessment_helpers import GOOD_SHEET, FakeOCR, HashEmbedder, fake_llm_factory
from backend.tests.sheet_files import encoded, pdf_of, picture
from backend.tests.test_assessment_access import world  # noqa: F401
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401 (fixture)


# ---------- the search index ----------
class Store:
    """An in-memory Qdrant that counts and can refuse."""

    def __init__(self):
        self.real, self.refuse, self.sizes = QdrantClient(":memory:"), False, []

    def __getattr__(self, name):
        return getattr(self.real, name)

    def upsert(self, collection, points):
        self.sizes.append(len(points))
        if self.refuse and len(self.sizes) >= self.refuse:
            raise TimeoutError("vector store timed out")
        return self.real.upsert(collection, points=points)


def index(monkeypatch, rag, texts, assessment):
    monkeypatch.setattr(rag_service, "collect_chunks", lambda *_a, **_k: [ChunkRecord(t, "notes", "*", None, "n.txt") for t in texts])
    return rag_service.index_assessment(None, assessment, rag, None)


def stored(rag, assessment) -> set:
    points, _ = rag.client.scroll(rag.collection, scroll_filter=rag_service._assessment_filter(str(assessment.id)), limit=1000)
    return {p.payload["text"] for p in points}


@pytest.fixture()
def rag():
    return RAG(client=Store(), embedder=HashEmbedder(), collection="t")


def one() -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), subject_id=uuid.uuid4())


def test_indexing_again_replaces_what_was_there_and_nothing_of_another_assessment(monkeypatch, rag):
    a, b = one(), one()
    index(monkeypatch, rag, ["old one", "kept", "old two"], a)
    index(monkeypatch, rag, ["of b"], b)
    assert index(monkeypatch, rag, ["kept", "new"], a) == {"status": "INDEXED", "chunks": 2}
    assert stored(rag, a) == {"kept", "new"} and stored(rag, b) == {"of b"}


@pytest.mark.parametrize("fails_at", [1, 2])
def test_a_failure_while_indexing_leaves_the_earlier_passages(monkeypatch, rag, fails_at):
    a = one()
    index(monkeypatch, rag, ["old one", "old two"], a)
    rag.client.sizes, rag.client.refuse = [], fails_at
    out = index(monkeypatch, rag, [f"new {i}" for i in range(100)], a)
    assert out["status"] == "UNAVAILABLE" and "TimeoutError" in out["detail"]
    assert {"old one", "old two"} <= stored(rag, a)


def test_a_large_assessment_is_sent_in_parts(monkeypatch, rag):
    a, texts = one(), [f"passage {i}" for i in range(250)]
    assert index(monkeypatch, rag, texts, a)["chunks"] == 250
    assert stored(rag, a) == set(texts) and max(rag.client.sizes) <= rag_service.UPSERT_BATCH and sum(rag.client.sizes) == 250


def test_another_embedding_model_is_explained_and_changes_nothing(monkeypatch, rag):
    a = one()
    index(monkeypatch, rag, ["old"], a)
    longer = RAG(client=rag.client, embedder=SimpleNamespace(embed=lambda texts: [[1.0] * 128 for _ in texts]), collection="t")
    out = index(monkeypatch, longer, ["new"], a)
    assert out["status"] == "UNAVAILABLE" and "length 64" in out["detail"] and "QDRANT_COLLECTION" in out["detail"]
    assert stored(rag, a) == {"old"}


def _embedding_client(monkeypatch, answer):
    calls = []

    def embed_content(model, contents):
        calls.append(len(contents))
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[float(t)]) for t in contents][:answer])
    monkeypatch.setattr(evaluation_service, "get_client", lambda: SimpleNamespace(models=SimpleNamespace(embed_content=embed_content)))
    return calls


def test_texts_are_embedded_in_parts_and_keep_their_order(monkeypatch):
    calls = _embedding_client(monkeypatch, None)
    assert rag_service.GeminiEmbedder().embed([str(i) for i in range(250)]) == [[float(i)] for i in range(250)]
    assert calls == [100, 100, 50]


def test_a_vector_missing_in_the_answer_is_an_error_not_a_shift(monkeypatch):
    _embedding_client(monkeypatch, 2)
    with pytest.raises(rag_service.RAGUnavailableError, match="2 of 3"):
        rag_service.GeminiEmbedder().embed(["1", "2", "3"])


def test_a_passage_of_a_document_that_is_not_approved_is_not_given_to_the_ai(env, monkeypatch):
    """What an approval leaves in the index when its database transaction fails after indexing."""
    aid = setup_assessment(env)
    with new_session() as db:
        db.query(m.Document).filter_by(kind="reference").one().approved = False
        db.commit()
    prompts = []
    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory(calls=prompts))
    assert run(env, submit(env, aid))["status"] == "NEEDS_REVIEW"
    assert prompts and not any("advertises receiver buffer" in p for p in prompts)


@pytest.mark.parametrize("working_again", [False, True])
def test_a_model_answer_that_was_replaced_is_not_given_to_the_ai(env, monkeypatch, working_again):
    """The vector store failed while the new one was approved, so the index still holds the earlier one, marked as approved."""
    aid = setup_assessment(env)
    with new_session() as db:
        q1a = db.query(m.SubQuestion).filter_by(full_id="Q1a").one()
        sq_id, earlier = str(q1a.id), q1a.model_answer.text
    rag = rag_service.get_rag()
    with monkeypatch.context() as broken:
        broken.setattr(rag.client, "upsert", lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
        r = env.patch(f"/assessments/{aid}/subquestions/{sq_id}", json={"model_answer": "Three segments: SYN, SYN-ACK, ACK. Reworded."}, headers=F)
        assert r.status_code == 200, r.text
        assert env.post(f"/assessments/{aid}/approve", headers=F).status_code == 200
    assert any(earlier in p.payload["text"] for p in rag.client.scroll("t", limit=100)[0])
    if working_again:
        assert env.post(f"/assessments/{aid}/approve", headers=F).status_code == 200
    prompts = []
    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory(calls=prompts))
    run(env, submit(env, aid))
    assert prompts and any("Reworded" in p for p in prompts) and not any(earlier in p for p in prompts)
    assert any("[S1]" in p for p in prompts)  # what is approved and current is still given


# ---------- an evaluation that breaks off ----------
def with_text(odd: str):
    plain = fake_llm_factory()

    def llm(prompt):
        out = json.loads(plain(prompt))
        for c in out["criteria"]:
            c["rationale"] = f"before{odd}after"
        return json.dumps(out)  # escaped, as a provider sends it
    return llm


@pytest.mark.parametrize("odd", ["\x00", "\ud800", "\udfff"])
def test_a_character_no_database_stores_does_not_lose_the_evaluation(env, monkeypatch, odd):
    monkeypatch.setattr(text_evaluator, "_default_llm", with_text(odd))
    sheet = run(env, submit(env, setup_assessment(env)))
    assert [r["ai_marks"] for r in sheet["responses"]] == [4, 2]
    assert sheet["responses"][0]["criteria"][0]["evidence"]["rationale"] == "beforeafter"


def test_an_unexpected_error_is_recorded_and_the_answer_goes_to_a_person(env, monkeypatch):
    aid, real = setup_assessment(env), review_service.recompute_submission_result
    sid = submit(env, aid)
    from backend.app.services import orchestrator
    evaluate = orchestrator.evaluate_response

    def broken(db, rid, **kw):
        if db.get(m.SubQuestion, db.get(m.StudentResponse, rid).subquestion_id).full_id == "Q1a":
            raise KeyError("secret detail of the answer")
        return evaluate(db, rid, **kw)
    monkeypatch.setattr(orchestrator, "evaluate_response", broken)
    first, second = run(env, sid)["responses"]
    assert first["ai_marks"] is None and first["review_reasons"].count("EVALUATION_CRASHED") == 1
    assert second["ai_marks"] == 2 and "EVALUATION_CRASHED" not in second["review_reasons"]
    with new_session() as db:
        row = db.query(m.AuditLog).filter_by(action="evaluation.failed").one()
        assert (row.entity_id, row.payload) == (first["id"], {"error": "KeyError"})
    monkeypatch.setattr(orchestrator, "evaluate_response", evaluate)
    assert env.post(f"/submissions/{sid}/evaluate", headers=F).status_code in (200, 202)
    again = env.get(f"/submissions/{sid}", headers=F).json()["responses"][0]
    assert again["ai_marks"] == 4 and "EVALUATION_CRASHED" not in again["review_reasons"]
    assert real is review_service.recompute_submission_result


# ---------- the name on the sheet ----------
def test_a_name_above_the_first_answer_is_shown_to_faculty_and_not_sent_to_the_ai(env, monkeypatch):
    ocr_service.set_ocr_backend(FakeOCR("Name: Made Up Person  Roll 12\n" + GOOD_SHEET))
    prompts = []
    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory(calls=prompts))
    sheet = run(env, submit(env, setup_assessment(env)))
    assert [r["ai_marks"] for r in sheet["responses"]] == [4, 2]
    assert prompts and not any("Made Up Person" in p for p in prompts) and not any("Made Up Person" in r["student_text"] for r in sheet["responses"])
    assert all(r["region_ref"]["above_first_number"] == "Name: Made Up Person  Roll 12" for r in sheet["responses"])


# ---------- files ----------
A = "Q1(a) The client sends SYN."


def send(w, name, content, roll="R050"):
    return w["alice"].post(f"/assessments/{w['X']['id']}/submissions", data={"roll_no": roll, "student_name": "P"},
                           files={"file": (name, content)})


def locked_pdf() -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_of(picture(A)))))
    writer.encrypt("secret")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.mark.parametrize("name, make, message", [
    ("s.pdf", locked_pdf, "password"),
    ("s.pdf", lambda: pdf_of(*[Image.new("1", (20, 20), 1)] * 31), "between 1 and 30 pages"),
    ("s.png", lambda: encoded(Image.new("1", (8001, 10), 1)), "exceeds maximum limit"),
    ("s.png", lambda: encoded(Image.new("1", (6000, 6000), 1)), "maximum limit"),
    ("s.jpg", lambda: b"\xff\xd8\xff\xe0 not a photo", "not a valid image"),
])
def test_a_file_that_can_never_be_read_is_refused_at_the_upload(world, name, make, message):
    r = send(world, name, make(), roll="R080")
    assert r.status_code == 422 and message in r.json()["detail"]
    assert "R080" not in str(world["alice"].get(f"/assessments/{world['X']['id']}/dashboard").json())


def test_a_pdf_that_only_forbids_printing_is_accepted(world):
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_of(picture(A)))))
    writer.encrypt(user_password="", owner_password="owner")
    out = io.BytesIO()
    writer.write(out)
    assert send(world, "s.pdf", out.getvalue()).status_code == 201


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P"])
def test_black_writing_on_a_transparent_picture_stays_readable(mode):
    img = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((20, 20, 60, 60), fill=(0, 0, 0, 255))
    if mode == "P":
        img = img.quantize(4)
    pixels = decode_image(encoded(img.convert(mode)))
    assert tuple(pixels[40, 40]) == (0, 0, 0) and tuple(pixels[80, 150]) == (255, 255, 255)


# ---------- what is given away ----------
def test_a_failed_write_does_not_put_personal_data_in_the_log(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/log.db")
    monkeypatch.setattr(db_session, "_engine", None)
    monkeypatch.setattr(db_session, "_SessionLocal", None)
    engine = db_session.get_engine()
    m.Base.metadata.create_all(engine)
    with new_session() as db:
        for _ in range(2):
            db.add(m.Student(roll_no="R1", name="Private Person"))
        with pytest.raises(IntegrityError) as failed:
            db.flush()
    assert "Private Person" not in str(failed.value)
    engine.dispose()


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"])
def test_the_api_documentation_is_off_by_default(path):
    assert TestClient(app).get(path).status_code == 404


def test_evaluation_traces_do_not_grow_without_end(monkeypatch):
    monkeypatch.setattr(orchestrator_service, "MAX_TRACES", 3)
    monkeypatch.setattr(orchestrator_service, "_trace_store", {})
    monkeypatch.setattr(orchestrator_service, "_trace_owner", {})
    from types import SimpleNamespace
    for n in range(5):
        orchestrator_service.store_trace(SimpleNamespace(trace_id=str(n)), "user:x", "a")
    assert [orchestrator_service.get_trace(str(n)) is not None for n in range(5)] == [False, False, True, True, True]
    assert orchestrator_service.trace_owner("0") == (orchestrator_service.NO_OWNER, None)
    assert orchestrator_service.trace_owner("4") == ("user:x", "a")

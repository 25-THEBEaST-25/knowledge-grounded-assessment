"""Regression tests for the workflow audit of December 2026: the search index, what a review was decided from, evaluations that
break off, the cost of the dashboard, and the indexes. The AI, OCR and embeddings are test doubles."""
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from qdrant_client import QdrantClient
from sqlalchemy import event

from backend.app.db import models as m
from backend.app.db.session import get_engine, new_session
from backend.app.services import evaluation_service, rag_service, read_models, replacements, review_service, text_evaluator
from backend.app.services.rag_service import RAG, ChunkRecord
from backend.tests.assessment_helpers import HashEmbedder, fake_llm_factory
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


# ---------- the rubric is part of what a person decides from ----------
def test_a_rubric_added_after_the_marks_were_decided_is_noticed(env):
    aid = setup_assessment(env, rubric=False)
    sid = submit(env, aid)
    sheet = run(env, sid)
    answer = next(r for r in sheet["responses"] if r["subquestion"] == "Q1a")
    assert env.post(f"/responses/{answer['id']}/review", json={"action": "MODIFY", "final_marks": 2, "comment": "read"}, headers=F).status_code == 200
    with new_session() as db:
        response = db.get(m.StudentResponse, uuid.UUID(answer["id"]))
        version = review_service.texts_version(db.get(m.SubQuestion, response.subquestion_id), response)
    from backend.tests.assessment_helpers import RUBRIC
    r = env.post(f"/assessments/{aid}/documents", data={"kind": "rubric"}, files={"file": ("r.txt", RUBRIC)}, headers=F)
    assert r.status_code == 201, r.text
    after = next(r for r in env.get(f"/submissions/{sid}", headers=F).json()["responses"] if r["subquestion"] == "Q1a")
    assert after["changed_since_review"] == ["criteria"]  # shown; whether it should also hold the result back is not decided
    with new_session() as db:
        response = db.get(m.StudentResponse, uuid.UUID(answer["id"]))
        assert review_service.texts_version(db.get(m.SubQuestion, response.subquestion_id), response) != version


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


# ---------- the dashboard ----------
def add_sheets(aid: str, first: int, count: int) -> None:
    with new_session() as db:
        questions = db.query(m.SubQuestion).join(m.Question).filter(m.Question.assessment_id == uuid.UUID(aid)).all()
        for i in range(first, first + count):
            student = m.Student(roll_no=f"N{i}", name=f"Student {i}")
            db.add(student)
            db.flush()
            sheet = m.Submission(assessment_id=uuid.UUID(aid), student_id=student.id, filename="s.png", file_sha256=f"h{i}", storage_path="x", status="NEEDS_REVIEW")
            db.add(sheet)
            db.flush()
            for q in questions[: 1 + i % 2]:
                answer = m.StudentResponse(submission_id=sheet.id, subquestion_id=q.id, text="x")
                db.add(answer)
                db.flush()
                db.add(m.EvaluationPlan(response_id=answer.id, response_type="TEXT", status="DONE"))
                if i % 3 == 0:
                    db.add(m.HumanReview(response_id=answer.id, reviewer="A", action="MODIFY", final_marks=1, max_marks=q.max_marks))
        db.commit()


def queries(call) -> int:
    seen = []
    listen = lambda *a: seen.append(a[2])  # noqa: E731
    event.listen(get_engine(), "before_cursor_execute", listen)
    try:
        call()
    finally:
        event.remove(get_engine(), "before_cursor_execute", listen)
    return len(seen)


def dashboard(aid: str) -> dict:
    with new_session() as db:
        return read_models.dashboard(db, db.get(m.Assessment, uuid.UUID(aid)))


def test_the_dashboard_costs_the_same_for_one_sheet_and_for_a_class(env):
    aid = setup_assessment(env)
    add_sheets(aid, 0, 1)
    few = queries(lambda: dashboard(aid))
    add_sheets(aid, 1, 30)
    assert queries(lambda: dashboard(aid)) == few <= 20


def test_the_dashboard_says_what_the_single_rules_say(env):
    """Also for a replaced sheet and an open permission."""
    aid = setup_assessment(env)
    add_sheets(aid, 0, 9)
    soon = datetime.now(timezone.utc) + timedelta(days=1)
    with new_session() as db:
        first, second, *_ = db.query(m.Submission).order_by(m.Submission.created_at).all()
        new = m.Submission(assessment_id=first.assessment_id, student_id=first.student_id, filename="n.png", file_sha256="n", storage_path="x", status="UPLOADED")
        db.add(new)
        db.flush()
        common = {"assessment_id": first.assessment_id, "reason": "r", "closes_at": soon}
        db.add(m.ReplacementPermission(student_id=first.student_id, submission_id=first.id, new_submission_id=new.id, **common))
        db.add(m.ReplacementPermission(student_id=second.student_id, submission_id=second.id, **common))
        db.commit()
    out = dashboard(aid)
    with new_session() as db:
        assert len(out["submissions"]) == 10
        for row in out["submissions"]:
            sub = db.get(m.Submission, uuid.UUID(row["id"]))
            alone = read_models.submission_view(db, sub, include_responses=False)
            assert {k: row[k] for k in ("missing_answers", "replaced_by", "replaces", "replacement_open")} == {
                k: alone[k] for k in ("missing_answers", "replaced_by", "replaces", "replacement_open")}
        current = [r for r in db.query(m.StudentResponse) if not replacements.replaced_by(db, db.get(m.Submission, r.submission_id))]
        reviewed = {str(r.id) for r in current if review_service.response_marks(db, r)["reviewed"]}
    assert {q["response_id"] for q in out["review_queue"]} == {str(r.id) for r in current} - reviewed
    assert sum(p["reviewed"] for p in out["question_progress"].values()) == len(reviewed) > 0
    assert sum(p["responses"] for p in out["question_progress"].values()) == len(current)


# ---------- times and indexes ----------
def test_every_time_has_an_offset(env):
    """SQLite returns none, and a browser would read such a time as its own."""
    aid = setup_assessment(env)
    sid = submit(env, aid)
    sheet = run(env, sid)
    env.post(f"/responses/{sheet['responses'][0]['id']}/review", json={"action": "ACCEPT"}, headers=F)
    answer = env.get(f"/submissions/{sid}", headers=F).json()["responses"][0]
    times = [answer["reviews"][0]["at"], answer["history"][0]["at"], env.get(f"/assessments/{aid}/audit", headers=F).json()[0]["at"]]
    assert all(datetime.fromisoformat(t.replace("Z", "+00:00")).tzinfo for t in times), times


def test_the_history_of_one_answer_is_found_by_index(env):
    indexes = {i["name"]: i["column_names"] for t in ("audit_logs", "evidence", "criterion_scores") for i in sa.inspect(get_engine()).get_indexes(t)}
    assert indexes["ix_audit_logs_entity_id_created_at"] == ["entity_id", "created_at"]
    assert indexes["ix_evidence_criterion_id"] == indexes["ix_criterion_scores_criterion_id"] == ["criterion_id"]

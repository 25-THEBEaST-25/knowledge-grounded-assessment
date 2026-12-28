"""The routes from before the assessment workflow refuse an empty model answer too.

The bug: /evaluation/evaluate, /handwritten/evaluate and /materials/approve accepted one, although the workflow does not.
An answer judged against nothing could be given full marks with no review asked for. These routes write no sheet and no
marks; they answer the caller, and the knowledge repository keeps what they approve.

Every test runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. Made-up people only."""
import json

import pytest

from backend.app.api import evaluation, handwritten
from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services.knowledge_repository import get_knowledge_repository
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)

EMPTY = pytest.mark.parametrize("text", ["", " \n\t", "\u200b\ufeff"], ids=["nothing", "spaces", "invisible"])


def aid(w):
    return w["X"]["id"]


def stored(w):
    return sorted((k.metadata.document_type, k.metadata.question_id or "", k.content)
                  for k in get_knowledge_repository().retrieve_by_assessment(aid(w)))


def evaluate(w, text, who="alice"):
    return w[who].post("/evaluation/evaluate", json={
        "assessment_id": aid(w), "question_id": "Q1b", "question": "State the purpose of the sliding window.",
        "student_answer": "It gives flow control.", "model_answer": text, "rubric": {"max_score": 2}})


def evaluate_sheet(w, *texts):
    questions = [{"question_id": f"Q{i}", "question": "q", "model_answer": t, "rubric": {"max_score": 2}} for i, t in enumerate(texts, 1)]
    return w["alice"].post("/handwritten/evaluate", data={"questions": json.dumps(questions), "assessment_id": aid(w)},
                           files={"image": ("s.png", png(4), "image/png")})


def approve(w, kind, text):
    q = {"question_id": "Q9", "question_text": "What is UDP?", "model_answer": text, "source": "text", "mapping_confidence": 1.0, "detected": True}
    return w["alice"].post("/materials/approve", json={"assessment_id": aid(w), "document_type": kind, "filename": "f.txt", "questions": [q]})


@EMPTY
def test_an_answer_is_never_judged_against_an_empty_model_answer(world, monkeypatch, text):
    monkeypatch.setattr(evaluation, "evaluate_with_orchestrator", lambda **_: pytest.fail("evaluated"))
    r = evaluate(world, text)
    assert r.status_code == 422 and r.json()["detail"] == "The model answer of Q1b is empty. Enter its text first."
    assert evaluate(world, text, who="bob").status_code == 404  # who may not use the assessment learns nothing more


@EMPTY
def test_a_sheet_is_never_judged_against_an_empty_model_answer(world, monkeypatch, text):
    monkeypatch.setattr(handwritten, "evaluate_handwritten_image", lambda *_, **__: pytest.fail("evaluated"))
    before = stored(world)
    r = evaluate_sheet(world, "Flow control.", text, text)
    assert r.status_code == 422 and "Q2, Q3" in r.json()["detail"] and "Q1" not in r.json()["detail"]
    assert stored(world) == before


@EMPTY
def test_an_empty_model_answer_is_not_approved_as_material(world, text):
    before = stored(world)
    r = approve(world, "model_answer", text)
    assert r.status_code == 422 and "Q9" in r.json()["detail"] and stored(world) == before
    with new_session() as db:
        assert db.query(m.AuditLog).filter_by(action="material.approved").count() == 0


@EMPTY
def test_a_question_paper_needs_no_model_answer_and_stores_none(world, text):
    before = stored(world)
    assert approve(world, "question_paper", text).status_code == 200
    added = [k for k in stored(world) if k not in before]
    assert added and all(kind == "question_paper" for kind, _, _ in added)

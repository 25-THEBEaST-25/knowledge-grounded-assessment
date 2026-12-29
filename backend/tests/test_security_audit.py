"""Regression tests for the security audit of December 2026. Uses the world of test_assessment_access: Alice owns X
(R001, Sam's), Bob owns Y (R002, Sue's). Made-up people only."""
import uuid

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from backend.app.db import models as m
from backend.app.db import session as db_session
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import invitations, orchestrator_service, pipeline_service
from backend.tests.account_helpers import PASSWORD, client, db_engine, fast_hashing  # noqa: F401
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import world  # noqa: F401


# ---------- student invitations ----------
def invite(who, aid, roll):
    assert who.post(f"/assessments/{aid}/students", json={"students": [{"roll_no": roll, "name": "New"}]}).status_code == 200
    return who.post("/auth/invites", json={"role": "student", "roll_no": roll, "assessment_id": aid})


def register(code, email="someone@example.test"):
    return TestClient(app).post("/auth/register", json={"code": code, "email": email, "name": "Someone", "password": PASSWORD})


def has_account(roll):
    with new_session() as db:
        return db.query(m.Student).filter_by(roll_key=m.roll_key(roll)).one().user_id is not None


def test_an_old_code_no_longer_claims_a_student_of_another_course(world):
    code = invite(world["alice"], world["X"]["id"], "R300").json()["code"]
    y = world["Y"]["id"]
    assert world["bob"].post(f"/assessments/{y}/submissions", data={"roll_no": "R300"},
                             files={"file": ("a.png", png(9))}).status_code == 201
    r = register(code)
    assert r.status_code == 400 and r.json()["detail"] == invitations.INVALID_CODE
    assert not has_account("R300")
    with new_session() as db:  # refused as a whole: no account without a roll number is left behind
        assert db.query(m.User).filter_by(email="someone@example.test").first() is None


def test_a_code_ends_with_its_makers_ownership(world):
    x = world["X"]["id"]
    code = invite(world["alice"], x, "R301").json()["code"]
    with new_session() as db:
        db.query(m.AssessmentMember).filter_by(assessment_id=uuid.UUID(x), role="owner").delete()
        db.commit()
    assert register(code).status_code == 400
    assert not has_account("R301")


def test_an_admins_code_still_works_for_a_student_of_any_course(world):
    r = world["admin"].post("/auth/invites", json={"role": "student", "roll_no": "R302"})
    invite(world["alice"], world["X"]["id"], "R302")
    assert register(r.json()["code"]).status_code == 200


def test_inviting_can_be_left_to_admins(world, monkeypatch):
    before = invite(world["alice"], world["X"]["id"], "R303").json()["code"]
    monkeypatch.setenv("STUDENT_INVITES_BY_FACULTY", "false")
    r = invite(world["alice"], world["X"]["id"], "R304")
    assert r.status_code == 403 and "administrator" in r.json()["detail"]
    assert register(before).status_code == 400  # an earlier code does not get around it
    assert world["admin"].post("/auth/invites", json={"role": "student", "roll_no": "R304"}).status_code == 201


# ---------- what leaves the server ----------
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


@pytest.mark.parametrize("allowed", [None, "false", "true"])
def test_no_picture_of_an_answer_is_sent_unless_that_is_switched_on(monkeypatch, allowed):
    from backend.app.schemas.handwritten import QuestionSpec
    from backend.app.services.segmentation_service import segment_answers
    from backend.tests.test_pipeline_evidence import _confident_evaluator, _make_ocr
    monkeypatch.delenv("VISUAL_FALLBACK_ENABLED", raising=False)
    if allowed is None:
        monkeypatch.delenv("VISUAL_EVALUATION_ENABLED", raising=False)
    else:
        monkeypatch.setenv("VISUAL_EVALUATION_ENABLED", allowed)
    ocr = _make_ocr([("Q1. faint", 0.2, [5, 5, 40, 15])], image=np.zeros((100, 100, 3), np.uint8))
    sent = []

    def evaluator(question, student_answer, model_answer, rubric, ocr_confidence, image_bytes):
        sent.append(image_bytes)
        return _confident_evaluator()

    pipeline_service.evaluate_segments(segment_answers(ocr.text).segments, [QuestionSpec(
        question_id="Q1", question="Q", model_answer="M", rubric={"max_score": 10})], ocr.mean_confidence,
        evaluator=evaluator, ocr=ocr)
    assert len(sent) == 1 and (sent[0] is not None) == (allowed == "true")


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"])
def test_the_api_documentation_is_off_by_default(path):
    assert TestClient(app).get(path).status_code == 404


# ---------- effort ----------
def test_a_page_view_draws_only_that_page(world, monkeypatch):
    from backend.app.api import assessments
    from backend.tests.test_multimodal_answers import pdf_of, picture
    x, drawn, real = world["X"]["id"], [], assessments.render_pdf_pages
    r = world["alice"].post(f"/assessments/{x}/submissions", data={"roll_no": "R305"},
                            files={"file": ("a.pdf", pdf_of(picture("one"), picture("two"), picture("three")))})
    sid = r.json()["submission_id"]

    def counted(*a, **kw):
        out = real(*a, **kw)
        drawn.append(len(out))
        return out

    monkeypatch.setattr(assessments, "render_pdf_pages", counted)
    pages = {n: world["alice"].get(f"/submissions/{sid}/page/{n}") for n in (1, 2, 3)}
    assert drawn == [1, 1, 1] and len({r.content for r in pages.values()}) == 3
    for n in (0, -1, 4, 1000):
        assert world["alice"].get(f"/submissions/{sid}/page/{n}").status_code == 404, n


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

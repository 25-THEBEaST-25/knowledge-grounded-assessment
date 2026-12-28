"""Published results are locked. A correction needs an explicit, audited unpublish by someone allowed to publish; the
student sees nothing until the result is published again, and then only the corrected marks."""
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import review_service, submission_service
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.test_assessment_access import accept_all, world  # noqa: F401


def _x(world):
    return world["X"]


def _publish(world, who="alice"):
    return world[who].post(f"/submissions/{_x(world)['submission']}/publish")


MESSAGE = "We are checking question 1 again."


def _unpublish(world, who="alice", reason="Q1a was marked against the wrong rubric line", message=MESSAGE):
    return world[who].post(f"/submissions/{_x(world)['submission']}/unpublish", json={"reason": reason, "message": message})


def _modify(world, who="alice", marks=0, response=0):
    rid = _x(world)["responses"][response]
    return world[who].post(f"/responses/{rid}/review", json={"action": "MODIFY", "final_marks": marks,
                                                             "comment": "corrected after a query"})


def _student_totals(world, who="sam"):
    return [r["final_total"] for r in world[who].get("/students/me/results").json()]


def _state(world) -> dict:
    """Everything a change to the published result would touch."""
    sid = uuid.UUID(_x(world)["submission"])
    with new_session() as db:
        res = db.query(m.AssessmentResult).filter_by(submission_id=sid).one()
        sub = db.get(m.Submission, sid)
        responses = db.query(m.StudentResponse).filter_by(submission_id=sid).all()
        return {"result": (res.published, res.status, res.ai_total, res.final_total, res.max_total),
                "submission": (sub.status, sub.ocr_review_confirmed),
                "texts": sorted(r.text for r in responses),
                "reviews": sorted((str(h.response_id), h.action, h.final_marks) for h in db.query(m.HumanReview)),
                "plans": db.query(m.EvaluationPlan).count()}


def _audit(world, action):
    with new_session() as db:
        return [(a.payload, a.actor_user_id) for a in db.query(m.AuditLog).filter_by(action=action)
                .order_by(m.AuditLog.created_at)]


@pytest.fixture()
def published(world):
    accept_all(world["alice"], _x(world))
    assert _publish(world).status_code == 200
    return world


def test_faculty_cannot_change_a_published_result_by_any_route(published):
    w, x = published, _x(published)
    before, seen = _state(w), _student_totals(w)
    s, r = x["submission"], x["responses"][0]
    attempts = [
        ("POST", f"/responses/{r}/review", {"json": {"action": "MODIFY", "final_marks": 0, "comment": "after publish"}}),
        ("POST", f"/responses/{r}/review", {"json": {"action": "REJECT", "final_marks": 0, "comment": "after publish"}}),
        ("POST", f"/responses/{r}/review", {"json": {"action": "ACCEPT"}}),
        ("PATCH", f"/responses/{r}/text", {"json": {"text": "a different answer"}}),
        ("POST", f"/submissions/{s}/confirm-ocr", {}),  # 422: a FINAL sheet is not confirmable anyway
        ("POST", f"/submissions/{s}/evaluate", {"params": {"sync": "true", "force": "true"}}),
        ("POST", f"/submissions/{s}/evaluate", {"params": {"force": "true"}}),
        ("POST", f"/submissions/{s}/process", {"params": {"sync": "true", "force": "true"}}),
    ]
    for who in ("alice", "pat", "gina"):  # the owner, a grader who may publish, a grader who may not
        for method, url, kw in attempts:
            res = w[who].request(method, url, **kw)
            expected = (409, 422) if url.endswith("/confirm-ocr") else (409,)
            assert res.status_code in expected, (who, method, url, res.status_code, res.text)
    assert "published" in w["alice"].post(f"/responses/{r}/review", json={"action": "ACCEPT"}).json()["detail"]
    assert _state(w) == before  # nothing changed: marks, reviews, texts, evaluations
    assert _student_totals(w) == seen


def test_only_the_owner_can_unpublish(published):
    w = published
    seen = _student_totals(w)
    assert _unpublish(w, "sam").status_code == 403    # the student
    assert _unpublish(w, "gina").status_code == 403   # a grader without the right to publish
    assert _unpublish(w, "bob").status_code == 404    # faculty outside the assessment
    assert _unpublish(w, "admin").status_code == 404  # admins see no marks
    assert _unpublish(w, "pat").status_code == 403    # a grader who may publish
    assert _student_totals(w) == seen and _audit(w, "result.unpublished") == []
    assert _unpublish(w, "alice").status_code == 200
    assert _student_totals(w) == []
    assert _publish(w, "pat").status_code == 200      # publishing stays possible for that grader


def test_the_student_is_told_with_the_message_and_never_the_reason(published):
    w = published
    assert _unpublish(w, reason="Suspected copying from R077").status_code == 200
    [notice] = w["sam"].get("/students/me/notices").json()
    assert (notice["kind"], notice["reason"], notice["assessment_id"]) == ("result_unpublished", MESSAGE, _x(w)["id"])
    for route in ("/students/me/notices", "/students/me/results", "/students/me/assessments", f"/students/me/assessments/{_x(w)['id']}"):
        shown = w["sam"].get(route).text
        assert "R077" not in shown and "copying" not in shown and "Alice" not in shown, route
    assert w["sue"].get("/students/me/notices").json() == []


@pytest.mark.parametrize("message", [None, "", "  ", "\u200b", "x" * 501, "a\u0007b"])
def test_nothing_is_unpublished_without_a_message_for_the_student(published, message):
    w, before = published, _state(published)
    assert _unpublish(w, message=message).status_code == 422
    assert w["alice"].post(f"/submissions/{_x(w)['submission']}/unpublish", json={"reason": "Wrong line"}).status_code == 422
    assert _state(w) == before and _audit(w, "result.unpublished") == [] and w["sam"].get("/students/me/notices").json() == []


def test_the_owner_unpublishes_with_a_reason_and_it_is_audited(published):
    w = published
    total = _state(w)["result"][3]
    assert _unpublish(w, reason="   ").status_code == 422
    assert w["alice"].post(f"/submissions/{_x(w)['submission']}/unpublish", json={}).status_code == 422
    assert _unpublish(w, reason="x" * 501).status_code == 422
    assert _unpublish(w).status_code == 200
    assert _unpublish(w).status_code == 422  # already unpublished
    [(payload, actor)] = _audit(w, "result.unpublished")
    assert payload == {"final_total": total, "reason": "Q1a was marked against the wrong rubric line"}
    assert actor == w["ids"]["alice"]
    state = _state(w)
    assert state["result"][0] is False and state["result"][3] == total  # withdrawn, marks kept


def test_a_correction_is_seen_only_after_republishing(published):
    w = published
    original = _student_totals(w)
    assert original and _student_totals(w, "sue") == []  # sue is not in this assessment
    assert _unpublish(w).status_code == 200
    assert _student_totals(w) == []  # withdrawn: no result at all, not a stale one
    portal = w["sam"].get("/students/me/assessments").json()
    assert all(not s["published"] for a in portal for s in a.get("submissions", []))

    assert _modify(w, marks=0).status_code == 200  # corrections are allowed now
    assert _student_totals(w) == []  # a partly corrected result stays hidden
    corrected = _state(w)["result"][3]
    assert corrected < original[0]

    assert _publish(w).status_code == 200
    assert _student_totals(w) == [corrected]
    assert _student_totals(w, "sue") == []
    [(payload, actor)] = _audit(w, "result.republished")
    assert payload == {"final_total": corrected, "final_total_when_unpublished": original[0]}
    assert actor == w["ids"]["alice"]
    assert len(_audit(w, "result.published")) == 1  # the first publication; the second is a republication
    assert _modify(w, marks=1).status_code == 409  # locked again


def test_publishing_again_changes_and_records_nothing(published):
    w = published
    before = _state(w)
    assert _publish(w).status_code == 200
    assert _state(w) == before and len(_audit(w, "result.published")) == 1


def test_a_result_is_not_published_while_its_sheet_is_being_evaluated(world):
    w = world
    accept_all(w["alice"], _x(w))
    sid = uuid.UUID(_x(w)["submission"])
    with new_session() as db:
        db.get(m.Submission, sid).status = "EVALUATING"
        db.commit()
    assert _publish(w).status_code == 409
    assert _student_totals(w) == []


def test_the_service_never_recomputes_a_published_result(published):
    sid = uuid.UUID(_x(published)["submission"])
    with new_session() as db:
        with pytest.raises(review_service.PublishedResultLockedError):
            review_service.recompute_submission_result(db, sid)
        db.rollback()


def test_a_restart_keeps_a_published_result_unchanged(published):
    """Older code could publish during an evaluation; a restart then releases the claim without touching marks."""
    w = published
    sid = uuid.UUID(_x(w)["submission"])
    before = _state(w)
    with new_session() as db:
        db.get(m.Submission, sid).status = "EVALUATING"
        db.commit()
    assert submission_service.release_interrupted_evaluations(new_session) == 1
    assert _state(w) == before

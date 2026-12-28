"""Regression tests: correcting OCR text must require faculty re-confirmation before re-evaluation,
and a refused evaluation must be reported to the client instead of being dropped in a background task.

Bug: the review page saved a correction (which resets OCR confirmation) and immediately requested
evaluation. The evaluate endpoint returned 202 and the background task refused to run, so nothing
happened and no error reached the faculty member."""
import uuid

from fastapi.testclient import TestClient

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import text_evaluator
from backend.tests.assessment_helpers import fake_llm_factory
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401  (env is a fixture)

CORRECTED = "The client sends SYN. The server replies SYN-ACK. The client sends ACK."


def _q1a(c, sid):
    return next(r for r in c.get(f"/submissions/{sid}", headers=F).json()["responses"] if r["subquestion"] == "Q1a")


def _evaluated_submission(c):
    aid = setup_assessment(c)
    sid = submit(c, aid)
    d = run(c, sid)  # process -> confirm OCR -> evaluate
    assert all(r["plan"]["status"] == "DONE" for r in d["responses"])
    return aid, sid


def _confirmed(sid) -> bool:
    with new_session() as db:
        return db.get(m.Submission, uuid.UUID(sid)).ocr_review_confirmed


def test_correcting_text_invalidates_previous_confirmation_and_is_visible(env):
    _, sid = _evaluated_submission(env)
    assert env.get(f"/submissions/{sid}", headers=F).json()["ocr_review_confirmed"] is True
    rid = _q1a(env, sid)["id"]

    assert env.patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F).status_code == 200

    assert _confirmed(sid) is False
    view = env.get(f"/submissions/{sid}", headers=F).json()
    assert view["ocr_review_confirmed"] is False  # the UI can tell faculty to re-confirm
    assert _q1a(env, sid)["plan"]["status"] == "PENDING"


def test_background_evaluate_on_unconfirmed_ocr_is_refused_with_visible_error(env, monkeypatch):
    _, sid = _evaluated_submission(env)
    calls = []
    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory(calls=calls))
    rid = _q1a(env, sid)["id"]
    env.patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F)

    # Background mode, exactly as the frontend calls it. Previously: 202 and a silently failing task.
    client = TestClient(app, raise_server_exceptions=False)
    for params in ({}, {"force": "true"}, {"sync": "true", "force": "true"}):
        r = client.post(f"/submissions/{sid}/evaluate", params=params, headers=F)
        assert r.status_code == 422, (params, r.status_code, r.text)
        assert "confirm" in r.json()["detail"].lower()

    assert calls == []  # nothing was evaluated on unconfirmed text
    assert _q1a(env, sid)["plan"]["status"] == "PENDING"


def test_evaluate_before_extraction_is_refused_with_visible_error(env):
    aid = setup_assessment(env)
    sid = submit(env, aid)  # uploaded, not processed
    client = TestClient(app, raise_server_exceptions=False)
    r = client.post(f"/submissions/{sid}/evaluate", headers=F)
    assert r.status_code == 422 and "not been extracted" in r.json()["detail"]
    r = client.post(f"/submissions/{sid}/confirm-ocr", headers=F)
    assert r.status_code == 422 and "extracted" in r.json()["detail"]


def test_reconfirmed_correction_is_reevaluated_without_rerunning_other_answers(env, monkeypatch):
    _, sid = _evaluated_submission(env)
    calls = []
    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory(calls=calls))
    rid = _q1a(env, sid)["id"]
    env.patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F)

    assert env.post(f"/submissions/{sid}/confirm-ocr", headers=F).status_code == 200
    r = env.post(f"/submissions/{sid}/evaluate", headers=F)  # background mode, no force
    assert r.status_code == 202, r.text

    assert len(calls) == 2 and all(CORRECTED in c for c in calls)  # only the corrected answer, with the corrected text
    q1a = _q1a(env, sid)
    assert q1a["plan"]["status"] == "DONE" and q1a["extraction_edited"]
    view = env.get(f"/submissions/{sid}", headers=F).json()
    assert view["ocr_review_confirmed"] is True and view["status"] == "NEEDS_REVIEW"


def test_reviewed_submission_keeps_its_protections_after_a_correction(env):
    _, sid = _evaluated_submission(env)
    responses = env.get(f"/submissions/{sid}", headers=F).json()["responses"]
    for r in responses:
        assert env.post(f"/responses/{r['id']}/review", json={"action": "ACCEPT"}, headers=F).status_code == 200
    before = env.get(f"/submissions/{sid}", headers=F).json()
    assert before["status"] == "FINAL"

    rid = _q1a(env, sid)["id"]
    env.patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F)
    client = TestClient(app, raise_server_exceptions=False)

    # Reprocessing a reviewed submission is still refused: the extracted answers are not replaced.
    ids_before = sorted(r["id"] for r in before["responses"])
    r = client.post(f"/submissions/{sid}/process", params={"sync": "true", "force": "true"}, headers=F)
    assert r.status_code == 409 and "already reviewed" in r.json()["detail"]
    assert sorted(r["id"] for r in env.get(f"/submissions/{sid}", headers=F).json()["responses"]) == ids_before
    # Evaluation on the now-unconfirmed text is refused, visibly.
    r = client.post(f"/submissions/{sid}/evaluate", headers=F)
    assert r.status_code == 422

    after = env.get(f"/submissions/{sid}", headers=F).json()
    assert after["result"]["final_total"] == before["result"]["final_total"]
    assert all(len(r["reviews"]) == 1 for r in after["responses"])  # reviews are never discarded

"""Regression tests: processing an answer sheet must never run underneath an evaluation, another processing
run, or a faculty action on the same submission.

The bug: POST /submissions/{id}/process?force=true only checked for faculty reviews. During a running
evaluation it was accepted (202) and its background task deleted every answer the evaluation was marking,
overwrote EVALUATING with PROCESSING and re-extracted the sheet; the run then failed on answers that no longer
existed. An endpoint status check alone would not have been enough: an evaluation could start between the
check and the background task. And because PROCESSING was set and cleared inside one transaction, no other
request ever saw it: two processing requests both ran OCR, a review or correction could land on answers about
to be deleted, and an unexpected failure left the submission in its old status instead of FAILED.

The fix claims processing with a compare-and-set on the submission row, committed before anything is
scheduled, the same mechanism as the evaluation claim (claim_evaluation). Interleavings are made deterministic by
issuing the competing request from inside the running operation (see test_evaluation_correction_concurrency.py).
The PostgreSQL-only tests in test_evaluation_concurrency_postgres.py cover the same races under real row locks."""
import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import answer_mapping, ocr_service, submission_service as subs
from backend.tests.assessment_helpers import GOOD_SHEET, FakeOCR
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401  (env is a fixture)
from backend.tests.test_evaluation_correction_concurrency import (
    CORRECTED, _assert_scored_text_is_current, _audit_actions, _before_answer_is_planned, _client,
    _confirmed_submission, _evaluate, _recording_llm, _resp, _status, _view,
)
from backend.tests.test_reprocess_reviewed_submission import scheduled  # noqa: F401  (scheduled is a fixture)

PROCESS_PARAMS = [{"force": "true"}, {"force": "true", "sync": "true"}, {}, {"sync": "true"}]
PROCESS_IDS = ["force", "force-sync", "unforced", "unforced-sync"]


class HookedOCR(FakeOCR):
    """Counts OCR calls and runs `during()` once, while the first page is being read."""
    def __init__(self, text=GOOD_SHEET, during=None):
        super().__init__(text)
        self.calls, self.during, self.results = 0, during, []

    def extract(self, image_bytes):
        self.calls += 1
        if self.during and not self.results:
            self.results.append(self.during())
        return super().extract(image_bytes)


def _use_ocr(ocr):
    ocr_service.set_ocr_backend(ocr)
    ocr_service.clear_ocr_cache()
    return ocr


def _process(sid, **params):
    return _client().post(f"/submissions/{sid}/process", params=params, headers=F)


def _snapshot(c, sid):
    """Everything a refused request must leave untouched."""
    view = _view(c, sid)
    with new_session() as db:
        rids = [uuid.UUID(r["id"]) for r in view["responses"]]
        scores = sorted((str(s.response_id), str(s.criterion_id), s.awarded)
                        for s in db.query(m.CriterionScore).filter(m.CriterionScore.response_id.in_(rids)))
        reviews = sorted(str(h.id) for h in db.query(m.HumanReview).filter(m.HumanReview.response_id.in_(rids)))
    return {"status": view["status"], "error": view.get("error"), "ocr_review_confirmed": view["ocr_review_confirmed"],
            "responses": sorted((r["id"], r["student_text"], (r["plan"] or {}).get("status")) for r in view["responses"]),
            "scores": scores, "reviews": reviews, "result": view["result"]}


def _review_count(sid) -> int:
    with new_session() as db:
        return (db.query(m.HumanReview).join(m.StudentResponse)
                .filter(m.StudentResponse.submission_id == uuid.UUID(sid)).count())


# ---------------------------------------------------------------- 1 + 2. processing during a running evaluation
@pytest.mark.parametrize("params", PROCESS_PARAMS, ids=PROCESS_IDS)
def test_process_during_a_running_evaluation_is_refused_and_nothing_is_scheduled(env, scheduled, monkeypatch, params):
    sid = _confirmed_submission(env)
    prompts = _recording_llm(monkeypatch)
    ocr = _use_ocr(HookedOCR())
    ids_before = {r["id"] for r in _view(env, sid)["responses"]}
    seen = {}

    def reprocess():  # Q1(a) is already scored; the run is about to evaluate Q1(b)
        seen["before"] = _snapshot(env, sid)
        scheduled.clear()
        r = _process(sid, **params)
        seen["scheduled"], seen["after"] = list(scheduled), _snapshot(env, sid)
        return r
    done = _before_answer_is_planned(monkeypatch, "Q1b", reprocess)

    outcome = _evaluate(sid)

    r = done[0]
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert "being evaluated" in detail and "Nothing was changed" in detail and "force" in detail
    assert seen["scheduled"] == [] and ocr.calls == 0  # refused before anything was queued or read
    assert seen["after"] == seen["before"]  # answers, plans, confirmation and status untouched
    # the evaluation was not disturbed: both answers scored on the text they still hold
    assert outcome["evaluated"] == 2 and outcome["failed"] == 0 and outcome["stale"] == 0
    view = _view(env, sid)
    assert {x["id"] for x in view["responses"]} == ids_before
    assert view["status"] == "NEEDS_REVIEW" and view["ocr_review_confirmed"] is True
    assert all(x["plan"]["status"] == "DONE" for x in view["responses"])
    _assert_scored_text_is_current(env, sid, prompts)


@pytest.mark.parametrize("params", PROCESS_PARAMS, ids=PROCESS_IDS)
def test_process_after_evaluation_was_claimed_but_before_it_ran_is_refused(env, scheduled, monkeypatch, params):
    """/evaluate commits its claim, then the background run starts later: processing in that gap is refused too."""
    sid = _confirmed_submission(env)
    _recording_llm(monkeypatch)
    ocr = _use_ocr(HookedOCR())
    with new_session() as db:
        subs.claim_evaluation(db, uuid.UUID(sid))
        db.commit()
    before = _snapshot(env, sid)
    scheduled.clear()

    r = _process(sid, **params)

    assert r.status_code == 409 and "being evaluated" in r.json()["detail"], r.text
    assert scheduled == [] and ocr.calls == 0
    assert _snapshot(env, sid) == before
    assert subs.run_claimed_evaluation(new_session, uuid.UUID(sid))["evaluated"] == 2
    assert _status(sid) == "NEEDS_REVIEW"


# ---------------------------------------------------------------- 3. two processing requests at once
@pytest.mark.parametrize("params", PROCESS_PARAMS, ids=PROCESS_IDS)
def test_second_process_request_while_one_is_running_is_refused(env, scheduled, params):
    sid = submit(env, setup_assessment(env))
    second = {}

    def another_request():
        scheduled.clear()
        second["response"] = _process(sid, **params)
        second["scheduled"] = list(scheduled)
        second["status"] = _status(sid)
    ocr = _use_ocr(HookedOCR(during=another_request))

    first = _process(sid, sync="true")

    assert first.status_code == 202, first.text
    r = second["response"]
    assert r.status_code == 409, r.text
    assert "already being processed" in r.json()["detail"]
    assert second["scheduled"] == []
    assert second["status"] == "PROCESSING"  # the running extraction is visible to other requests
    assert ocr.calls == 1  # the sheet was read once, by the first request only
    view = _view(env, sid)
    assert view["status"] == "NEEDS_REVIEW" and len(view["responses"]) == 2


def test_forced_reprocess_while_a_forced_reprocess_runs_is_refused(env):
    sid = submit(env, setup_assessment(env))
    first = run(env, sid, evaluate="false")
    second = {}
    ocr = _use_ocr(HookedOCR(during=lambda: second.setdefault("r", _process(sid, force="true", sync="true"))))

    assert _process(sid, force="true", sync="true").status_code == 202

    assert second["r"].status_code == 409 and "already being processed" in second["r"].json()["detail"]
    assert ocr.calls == 1
    view = _view(env, sid)
    assert len(view["responses"]) == 2
    assert {x["id"] for x in view["responses"]}.isdisjoint({x["id"] for x in first["responses"]})


# ---------------------------------------------------------------- 4. processing racing evaluation startup
@pytest.mark.parametrize("params", [{"force": "true"}, {"force": "true", "sync": "true"}], ids=["force", "force-sync"])
def test_evaluation_claimed_after_the_process_request_read_the_status_wins(env, scheduled, monkeypatch, params):
    """The request reads NEEDS_REVIEW; an evaluation claim commits before the request acts on it. The status
    it read is stale, so a status check alone would let the reprocess through."""
    sid = _confirmed_submission(env)
    _recording_llm(monkeypatch)
    ocr = _use_ocr(HookedOCR())
    original, fired = subs._will_reextract, []

    def evaluation_starts_now(sub, force):
        if not fired:
            fired.append(True)
            with new_session() as other:
                subs.claim_evaluation(other, sub.id)
                other.commit()
        return original(sub, force)
    monkeypatch.setattr(subs, "_will_reextract", evaluation_starts_now)
    scheduled.clear()

    r = _process(sid, **params)

    assert fired, "the process request must have read the status before the evaluation claim"
    assert r.status_code == 409 and "being evaluated" in r.json()["detail"], r.text
    assert scheduled == [] and ocr.calls == 0
    assert _status(sid) == "EVALUATING"
    assert subs.run_claimed_evaluation(new_session, uuid.UUID(sid))["evaluated"] == 2  # the evaluation is intact


def test_evaluate_while_processing_is_refused_and_confirmation_is_reset(env, monkeypatch):
    sid = _confirmed_submission(env)
    _recording_llm(monkeypatch)
    seen = {}

    def evaluate_now():
        seen["evaluate"] = _client().post(f"/submissions/{sid}/evaluate", headers=F)
        seen["confirm"] = _client().post(f"/submissions/{sid}/confirm-ocr", headers=F)
    _use_ocr(HookedOCR(during=evaluate_now))

    assert _process(sid, force="true", sync="true").status_code == 202

    assert seen["evaluate"].status_code == 409 and "being processed" in seen["evaluate"].json()["detail"]
    assert seen["confirm"].status_code == 409 and "being processed" in seen["confirm"].json()["detail"]
    view = _view(env, sid)
    assert view["status"] == "NEEDS_REVIEW" and view["ocr_review_confirmed"] is False  # new text needs confirming
    assert env.post(f"/submissions/{sid}/evaluate", headers=F).status_code == 422


# ---------------------------------------------------------------- 5. processing after evaluation completed
def test_forced_reprocess_after_evaluation_completed_is_accepted_and_needs_confirmation_again(env, scheduled):
    sid = submit(env, setup_assessment(env))
    first = run(env, sid)  # processed, confirmed, evaluated in the background; nobody reviewed anything
    assert first["status"] == "NEEDS_REVIEW" and all(r["plan"]["status"] == "DONE" for r in first["responses"])
    ocr = _use_ocr(HookedOCR())
    scheduled.clear()

    r = env.post(f"/submissions/{sid}/process", params={"force": "true"}, headers=F)

    assert r.status_code == 202 and r.json()["status"] == "ACCEPTED", r.text
    assert scheduled == ["_bg_process_and_evaluate"] and ocr.calls == 1
    view = _view(env, sid)
    assert view["status"] == "NEEDS_REVIEW" and view["ocr_review_confirmed"] is False
    assert {x["id"] for x in view["responses"]}.isdisjoint({x["id"] for x in first["responses"]})
    assert env.post(f"/submissions/{sid}/evaluate", headers=F).status_code == 422  # confirm the new text first


def test_unforced_process_of_an_extracted_submission_schedules_nothing(env, scheduled):
    sid = submit(env, setup_assessment(env))
    run(env, sid, evaluate="false")
    before = _snapshot(env, sid)
    scheduled.clear()

    r = env.post(f"/submissions/{sid}/process", headers=F)

    assert r.status_code == 202 and r.json()["skipped"] is True, r.text
    assert scheduled == []
    assert _snapshot(env, sid) == before


# ---------------------------------------------------------------- 6. faculty reviews and corrections
def test_review_during_processing_is_refused_not_lost(env, monkeypatch):
    sid = submit(env, setup_assessment(env))
    _recording_llm(monkeypatch)
    rid = run(env, sid)["responses"][0]["id"]  # evaluated, not yet reviewed
    seen = {}
    _use_ocr(HookedOCR(during=lambda: seen.setdefault(
        "r", _client().post(f"/responses/{rid}/review", json={"action": "ACCEPT"}, headers=F))))

    assert _process(sid, force="true", sync="true").status_code == 202

    r = seen["r"]
    assert r.status_code == 409, r.text
    assert "being processed" in r.json()["detail"] and "not saved" in r.json()["detail"]
    assert _review_count(sid) == 0
    assert "review.accept" not in _audit_actions(rid)


def test_correction_during_processing_is_refused_not_silently_discarded(env):
    sid = submit(env, setup_assessment(env))
    rid = run(env, sid, evaluate="false")["responses"][0]["id"]
    seen = {}
    _use_ocr(HookedOCR(during=lambda: seen.setdefault(
        "r", _client().patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F))))

    assert _process(sid, force="true", sync="true").status_code == 202

    assert seen["r"].status_code == 409, seen["r"].text
    assert "being processed" in seen["r"].json()["detail"]
    assert all(r["student_text"] != CORRECTED for r in _view(env, sid)["responses"])


def test_reviewed_submission_is_still_never_reprocessed(env, scheduled, monkeypatch):
    sid = submit(env, setup_assessment(env))
    _recording_llm(monkeypatch)
    rid = run(env, sid)["responses"][0]["id"]
    assert env.post(f"/responses/{rid}/review", json={"action": "ACCEPT"}, headers=F).status_code == 200
    before = _snapshot(env, sid)
    ocr = _use_ocr(HookedOCR())
    scheduled.clear()

    for params in ({"force": "true"}, {"force": "true", "sync": "true"}):
        r = _process(sid, **params)
        assert r.status_code == 409 and "already reviewed" in r.json()["detail"], r.text
    assert scheduled == [] and ocr.calls == 0
    assert _snapshot(env, sid) == before
    assert _review_count(sid) == 1


def test_review_committed_between_the_status_read_and_the_claim_blocks_the_reprocess(env, scheduled, monkeypatch):
    """The process request finds no review, then one commits before it claims: the claim must see it."""
    sid = submit(env, setup_assessment(env))
    _recording_llm(monkeypatch)
    rid = run(env, sid)["responses"][0]["id"]
    ocr = _use_ocr(HookedOCR())
    original, fired = subs._will_reextract, []

    def review_now(sub, force):
        if not fired:
            fired.append(_client().post(f"/responses/{rid}/review", json={"action": "ACCEPT"}, headers=F).status_code)
        return original(sub, force)
    monkeypatch.setattr(subs, "_will_reextract", review_now)
    scheduled.clear()

    r = _process(sid, force="true")

    assert fired == [200]
    assert r.status_code == 409 and "already reviewed" in r.json()["detail"], r.text
    assert scheduled == [] and ocr.calls == 0
    assert _review_count(sid) == 1
    assert _status(sid) == "NEEDS_REVIEW"  # the refused claim was rolled back


# ---------------------------------------------------------------- 7. failure and restart recovery
def test_ocr_failure_releases_processing_and_retry_works(env):
    sid = submit(env, setup_assessment(env))

    class DownOCR(FakeOCR):
        def extract(self, image_bytes):
            raise ocr_service.OCRUnavailableError("PaddleOCR is not installed")
    _use_ocr(DownOCR(GOOD_SHEET))

    assert _process(sid, sync="true").status_code == 202
    assert _status(sid) == "FAILED"

    _use_ocr(HookedOCR())
    assert _process(sid, sync="true").status_code == 202  # FAILED is retried without force
    assert _status(sid) == "NEEDS_REVIEW"


@pytest.mark.parametrize("params", [{}, {"sync": "true"}], ids=["background", "sync"])
def test_unexpected_processing_crash_marks_failed_and_retry_works(env, monkeypatch, params):
    sid = submit(env, setup_assessment(env))
    _use_ocr(HookedOCR())

    def boom(*a, **kw):
        raise RuntimeError("segmenter bug")
    with monkeypatch.context() as patched:
        patched.setattr(answer_mapping, "segment_answers", boom)  # the segmenter processing runs
        _process(sid, **params)

    view = _view(env, sid)
    assert view["status"] == "FAILED" and "retry" in (view["error"] or "").lower()  # never stuck in PROCESSING
    _use_ocr(HookedOCR())
    assert _process(sid, sync="true").status_code == 202
    assert _status(sid) == "NEEDS_REVIEW"


def test_processing_interrupted_by_a_restart_is_released_at_startup(env, monkeypatch):
    sid = _confirmed_submission(env)
    ids_before = {r["id"] for r in _view(env, sid)["responses"]}
    with new_session() as db:  # the claim committed, then the process died before the background task ran
        assert subs.claim_processing(db, uuid.UUID(sid), force=True) is True
        db.commit()
    assert _status(sid) == "PROCESSING"
    assert _process(sid, force="true").status_code == 409  # held until released
    assert _client().post(f"/submissions/{sid}/evaluate", headers=F).status_code == 409

    with TestClient(app):  # startup
        pass

    view = _view(env, sid)
    assert view["status"] == "FAILED" and "interrupted" in view["error"].lower()
    assert view["ocr_review_confirmed"] is False
    assert {x["id"] for x in view["responses"]} == ids_before  # nothing was deleted
    assert "submission.processing_interrupted" in _audit_actions(sid)
    _use_ocr(HookedOCR())
    assert _process(sid, sync="true").status_code == 202  # Retry
    assert _status(sid) == "NEEDS_REVIEW"


def test_processing_startup_recovery_failure_does_not_stop_the_app(env, monkeypatch, caplog):
    def broken(_factory):
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(subs, "release_interrupted_processing", broken)
    with caplog.at_level(logging.ERROR), TestClient(app) as c:
        assert c.get("/health").status_code == 200
    assert "interrupted processing" in caplog.text


def test_evaluation_release_never_overwrites_a_status_it_no_longer_holds(env, monkeypatch):
    """Defence in depth: if the EVALUATING claim was taken away mid-run (e.g. released by recovery in another
    process and reclaimed for processing), the ending run must not overwrite the new owner's status."""
    sid = _confirmed_submission(env)
    _recording_llm(monkeypatch)

    def claim_lost():
        with new_session() as db:
            db.get(m.Submission, uuid.UUID(sid)).status = "PROCESSING"
            db.commit()
    _before_answer_is_planned(monkeypatch, "Q1b", claim_lost)

    _evaluate(sid)

    assert _status(sid) == "PROCESSING"
    assert _resp(env, sid, "Q1a")["plan"]["status"] == "DONE"

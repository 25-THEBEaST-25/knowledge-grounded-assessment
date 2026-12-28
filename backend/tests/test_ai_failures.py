"""AI evaluation fails safely. Every provider failure (timeout, quota exhausted / 429, 503, network error, missing key)
and every malformed answer (not JSON, wrong shape, invalid status, missing criteria, empty) goes through the real
Gemini retry layer, the orchestrator and the review rules, and must end the same way:

- the answer's evaluation is FAILED with the reason, and it has NO AI marks (None, never 0, no criterion scores);
- ACCEPT is refused; a person resolves it with MODIFY (marks and a comment) or REJECT (a reason), or evaluates again;
- the submission cannot be published until a person has resolved every such answer; students see nothing before;
- an outage stops further provider calls in the same run (bounded retries, no loop over every answer).
Nothing here calls the real API: the Gemini client is replaced by a fake that raises or returns what each case needs."""
import json

import pytest
from google.genai import errors as genai_errors

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import evaluation_service, text_evaluator
from backend.tests.assessment_helpers import fake_llm_factory
from backend.tests.auth_helpers import sign_in
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401 (env: fixture)


class Timeout(Exception):
    """What the SDK raises when GEMINI_TIMEOUT_MS passes (any non-APIError is treated as transient)."""


def _api_error(code, status):
    return genai_errors.APIError(code, {"error": {"code": code, "status": status, "message": status}})


PROVIDER_FAILURES = {
    "timeout": (lambda: Timeout("DEADLINE_EXCEEDED"), "temporarily unavailable", 3),
    "quota exhausted (429)": (lambda: _api_error(429, "RESOURCE_EXHAUSTED"), "rate-limited", 3),
    "overloaded (503)": (lambda: _api_error(503, "UNAVAILABLE"), "provider returned an error", 3),
    "bad request (400)": (lambda: _api_error(400, "INVALID_ARGUMENT"), "provider returned an error", 1),
}

MALFORMED = {
    "not JSON": "I think the student did well.",
    "empty": "",
    "wrong shape": json.dumps({"score": 4}),
    "invalid status": json.dumps({"criteria": [{"code": "C1", "status": "GREAT", "confidence": 0.9}]}),
    "confidence out of range": json.dumps({"criteria": [{"code": "C1", "status": "SATISFIED", "confidence": 7}]}),
    "criteria missing": json.dumps({"criteria": [{"code": "Z9", "status": "SATISFIED", "confidence": 0.9}]}),
}


class FakeGemini:
    """Stands in for genai.Client: counts calls, and raises or answers per call."""

    def __init__(self, answer):
        self.answer, self.calls = answer, 0
        self.models = self

    def generate_content(self, model, contents, config=None):
        self.calls += 1
        out = self.answer(contents)
        if isinstance(out, Exception):
            raise out
        return type("R", (), {"text": out})()


@pytest.fixture
def gemini(monkeypatch):
    """Route the workflow's evaluator through the real _call_gemini (retries, error mapping) to a fake client."""
    monkeypatch.setattr(evaluation_service.time, "sleep", lambda s: None)
    monkeypatch.setattr(text_evaluator, "_default_llm", _real_default_llm())  # the env fixture installs a fake one

    def install(answer):
        fake = FakeGemini(answer)
        monkeypatch.setattr(evaluation_service, "_client", fake)
        return fake
    return install


def _real_default_llm():
    def llm(prompt):
        resp = evaluation_service._call_gemini(evaluation_service.get_model_name(), prompt)
        return getattr(resp, "text", "") or ""
    return llm


def _review(c, rid, **body):
    return c.post(f"/responses/{rid}/review", json=body, headers=F)


def _assert_failed_safely(env, d, reason):
    assert d["result"]["ai_total"] is None and d["result"]["final_total"] is None and d["result"]["review_required"]
    for r in d["responses"]:
        assert r["plan"]["status"] == "FAILED" and reason in r["plan"]["tasks"][0]["error"]
        assert r["ai_marks"] is None, "a failure must never read as 0 marks"
        assert all(c["awarded"] is None for c in r["criteria"]), "no criterion score may be stored"
        assert "EVALUATOR_FAILED" in r["review_reasons"] and r["needs_review"]
        refused = _review(env, r["id"], action="ACCEPT")
        assert refused.status_code == 422 and "AI evaluation of this answer failed" in refused.json()["detail"]
    with new_session() as db:
        assert db.query(m.CriterionScore).count() == 0 and db.query(m.HumanReview).count() == 0
    assert env.post(f"/submissions/{d['id']}/publish", headers=F).status_code == 422


def _resolve_by_hand_and_publish(env, d):
    a, b = d["responses"]
    assert _review(env, a["id"], action="MODIFY", final_marks=3).status_code == 422  # a comment is required
    assert _review(env, a["id"], action="MODIFY", final_marks=3, comment="marked by hand: AI failed").status_code == 200
    assert _review(env, b["id"], action="REJECT", comment="checked by hand: no credit").status_code == 200
    assert env.post(f"/submissions/{d['id']}/publish", headers=F).status_code == 200
    view = env.get(f"/submissions/{d['id']}", headers=F).json()
    assert view["result"]["final_total"] == 3 and view["result"]["ai_total"] is None
    assert [h["ai_marks"] for r in view["responses"] for h in r["reviews"]] == [None, None]


@pytest.mark.parametrize("case", PROVIDER_FAILURES, ids=list(PROVIDER_FAILURES))
def test_a_provider_failure_records_no_marks_and_needs_a_person(env, gemini, case):
    make_error, reason, attempts = PROVIDER_FAILURES[case]
    fake = gemini(lambda contents: make_error())
    d = run(env, submit(env, setup_assessment(env)))
    _assert_failed_safely(env, d, reason)
    # bounded: the first answer used its attempts; the outage stopped calls for the second answer
    assert fake.calls == attempts
    assert "Not attempted" in d["responses"][1]["plan"]["tasks"][0]["error"]
    _resolve_by_hand_and_publish(env, d)


def test_a_missing_api_key_fails_safely_without_calling_anything(env, gemini, monkeypatch):
    monkeypatch.setattr(evaluation_service, "_client", None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    d = run(env, submit(env, setup_assessment(env)))
    _assert_failed_safely(env, d, "not configured")


@pytest.mark.parametrize("case", MALFORMED, ids=list(MALFORMED))
def test_a_malformed_answer_records_no_marks_and_needs_a_person(env, gemini, case):
    fake = gemini(lambda contents: MALFORMED[case])
    d = run(env, submit(env, setup_assessment(env)))
    reason = "empty" if case == "empty" else "invalid structured output" if case != "criteria missing" else "no decision"
    for r in d["responses"]:
        assert r["plan"]["status"] == "FAILED" and r["ai_marks"] is None
    if case != "empty":
        assert fake.calls == 2  # malformed output is per answer: not retried, and the next answer is still tried
        assert all(reason in r["plan"]["tasks"][0]["error"] for r in d["responses"]), d["responses"][0]["plan"]
    _resolve_by_hand_and_publish(env, d)


def test_success_proposes_marks_that_can_be_accepted(env, gemini):
    good = fake_llm_factory()
    fake = gemini(lambda contents: good(contents))
    d = run(env, submit(env, setup_assessment(env)))
    assert fake.calls == 4 and d["result"]["ai_total"] == 6  # two answers, each read twice
    assert all(r["plan"]["status"] == "DONE" and r["ai_marks"] is not None for r in d["responses"])
    for r in d["responses"]:
        assert _review(env, r["id"], action="ACCEPT").status_code == 200
    assert env.post(f"/submissions/{d['id']}/publish", headers=F).status_code == 200


def test_a_failed_answer_can_be_evaluated_again_once_the_provider_recovers(env, gemini):
    fake = gemini(lambda contents: _api_error(503, "UNAVAILABLE"))
    d = run(env, submit(env, setup_assessment(env)))
    assert d["result"]["ai_total"] is None
    good = fake_llm_factory()
    fake.answer = lambda contents: good(contents)
    assert env.post(f"/submissions/{d['id']}/evaluate", params={"sync": "true"}, headers=F).status_code == 202
    view = env.get(f"/submissions/{d['id']}", headers=F).json()
    assert view["result"]["ai_total"] == 6 and all(r["plan"]["status"] == "DONE" for r in view["responses"])


def test_one_bad_answer_leaves_no_partial_ai_total(env, gemini):
    good = fake_llm_factory()
    fake = gemini(lambda contents: "not json" if "Q1(b)" in str(contents) or "sliding" in str(contents) else good(contents))
    d = run(env, submit(env, setup_assessment(env)))
    statuses = sorted(r["plan"]["status"] for r in d["responses"])
    assert statuses == ["DONE", "FAILED"] and fake.calls == 3  # the good answer is read twice, the bad one fails at once
    assert d["result"]["ai_total"] is None  # never the sum of only the answers that worked


def test_a_student_sees_nothing_from_a_failed_evaluation(env, gemini):
    gemini(lambda contents: _api_error(429, "RESOURCE_EXHAUSTED"))
    d = run(env, submit(env, setup_assessment(env)))
    student = sign_in("student", name="Asha", roll_no="R001")
    results = env.get("/students/me/results", headers=student).json()
    assert d["id"] not in json.dumps(results) and "ai" not in json.dumps(results).lower()


@pytest.mark.parametrize("value,expected", [("2", 2), ("0", 0), ("-4", 0), ("99", 5), ("lots", 2), ("", 2)])
def test_the_retry_setting_is_bounded(monkeypatch, value, expected):
    monkeypatch.setenv("GEMINI_MAX_RETRIES", value)
    assert evaluation_service._max_retries_from_env() == expected


def test_the_older_evaluator_never_reads_a_missing_score_as_zero(monkeypatch):
    monkeypatch.setattr(evaluation_service, "_client", FakeGemini(lambda c: json.dumps({"feedback": "fine"})))
    with pytest.raises(evaluation_service.GeminiUnavailableError, match="no numeric score"):
        evaluation_service.evaluate_answer(question="Q", student_answer="A", model_answer="M",
                                           rubric={"max_score": 4, "criteria": []})


def test_an_answer_that_leaves_out_one_of_several_criteria_is_malformed():
    inp = text_evaluator.EvalInput(question="Q", student_answer="A", model_answer="M", context=[],
                                   criteria=[{"code": "C1", "description": "x", "max_marks": 1, "expected_concepts": []},
                                             {"code": "C2", "description": "y", "max_marks": 1, "expected_concepts": []}])
    only_c1 = json.dumps({"criteria": [{"code": "C1", "status": "SATISFIED", "confidence": 0.9}]})
    with pytest.raises(text_evaluator.EvaluatorOutputError, match="C2"):
        text_evaluator.evaluate(inp, lambda prompt: only_c1)


def test_an_accept_of_a_failed_evaluation_from_before_is_flagged_never_changed(env, gemini):
    """Data from earlier versions: ACCEPT on a failed evaluation recorded 0 marks nobody decided. They stay as they are,
    are flagged for a person, and a MODIFY with a comment replaces them (also after publishing, with an audit row)."""
    gemini(lambda contents: _api_error(503, "UNAVAILABLE"))
    d = run(env, submit(env, setup_assessment(env)))
    with new_session() as db:  # what the old rule stored
        for r in d["responses"]:
            db.add(m.HumanReview(response_id=__import__("uuid").UUID(r["id"]), reviewer="Dr. Earlier", action="ACCEPT",
                                 ai_marks=0.0, final_marks=0.0, comment=""))
        db.commit()
        from backend.app.services.review_service import recompute_submission_result
        recompute_submission_result(db, __import__("uuid").UUID(d["id"]))
        db.commit()
    view = env.get(f"/submissions/{d['id']}", headers=F).json()
    assert all(r["accepted_failed_evaluation"] and r["final_marks"] == 0 for r in view["responses"])
    assert view["result"]["final_total"] == 0  # unchanged: nothing is rewritten automatically
    a = view["responses"][0]
    assert _review(env, a["id"], action="MODIFY", final_marks=3, comment="re-marked by hand").status_code == 200
    view = env.get(f"/submissions/{d['id']}", headers=F).json()
    flags = {r["id"]: r["accepted_failed_evaluation"] for r in view["responses"]}
    assert flags[a["id"]] is False and list(flags.values()).count(True) == 1 and view["result"]["final_total"] == 3

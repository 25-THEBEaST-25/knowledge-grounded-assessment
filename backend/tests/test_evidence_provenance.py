"""Evidence, reasoning and provenance: what the evaluator quotes is checked against the answer, its reasoning is kept
apart, and every evaluation records what produced it. Uses the world of test_assessment_access (made-up people)."""
import json
import re
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import text_evaluator
from backend.app.services.text_evaluator import quote_in_answer
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401
from backend.tests.test_assessment_access import accept_all, world  # noqa: F401 (world is a fixture)


@pytest.mark.parametrize("quote,expected", [
    ("The server replies with SYN-ACK", True),
    ("the  SERVER replies\nwith syn-ack", True),  # case and spacing
    ("client sends SYN ... client sends ACK", True),  # parts joined by an ellipsis
    ("“The server replies with SYN-ACK.”", True),  # typographic quotes and end punctuation
    ("The server acknowledges the request", False),  # a paraphrase is not a quote
    ("client sends SYN ... a fourth packet", False),  # every part must be there
])
def test_a_quote_must_be_the_students_own_words(quote, expected):
    answer = "The client sends SYN to the server. The server replies with SYN-ACK. Then the client sends ACK."
    assert quote_in_answer(quote, answer) is expected


def _llm(evidence: str | None):
    """None: quote the first words of the answer in the prompt, exactly."""
    def llm(prompt: str) -> str:
        codes = re.findall(r'"code":\s*"(C\d+)"', prompt)
        answer = re.search(r"<student_answer_data>\n(.*)\n</student_answer_data>", prompt, re.S).group(1)
        quote = " ".join(answer.split()[:4]) if evidence is None else evidence
        return json.dumps({"criteria": [{"code": c, "status": "SATISFIED", "evidence": quote,
                                         "rationale": "Generated reasoning.", "confidence": 0.95,
                                         "source_refs": []} for c in codes]})
    return llm


def _evaluate_again(w, monkeypatch, evidence: str | None):
    monkeypatch.setattr(text_evaluator, "_default_llm", _llm(evidence))
    sid = w["X"]["submission"]
    r = w["alice"].post(f"/submissions/{sid}/evaluate", params={"sync": "true", "force": "true"})
    assert r.status_code in (200, 202), r.text
    return w["alice"].get(f"/submissions/{sid}").json()


def test_a_fabricated_quote_is_flagged_for_review_and_changes_no_mark(world, monkeypatch):
    w = world
    honest = _evaluate_again(w, monkeypatch, None)
    fabricated = _evaluate_again(w, monkeypatch, "Words the student never wrote")
    for before, after in zip(honest["responses"], fabricated["responses"]):
        assert after["ai_marks"] == before["ai_marks"]  # rules calculate marks; the flag asks for a person
        assert "QUOTE_NOT_IN_ANSWER" in after["review_reasons"] and after["needs_review"]
        assert "QUOTE_NOT_IN_ANSWER" not in before["review_reasons"]
        ev = after["criteria"][0]["evidence"]
        assert (ev["text"], ev["quote_in_answer"], ev["rationale"]) == (
            "Words the student never wrote", False, "Generated reasoning.")
    assert honest["responses"][0]["criteria"][0]["evidence"]["quote_in_answer"] is True


def test_every_evaluation_records_what_produced_it(world, monkeypatch):
    w = world
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    view = _evaluate_again(w, monkeypatch, None)
    r = view["responses"][0]
    p = r["provenance"]
    assert p["prompt_version"] == text_evaluator.PROMPT_VERSION
    assert re.fullmatch(r"[0-9a-f]{64}", p["prompt_sha256"])
    assert p["answer_sha256"] == text_evaluator.sha256(r["student_text"])
    assert [c["code"] for c in p["rubric"]] == [c["code"] for c in r["criteria"]]
    assert p["retrieval"]["status"] == r["retrieval"]["status"]
    with new_session() as db:
        res = (db.query(m.EvaluationResult).filter_by(response_id=uuid.UUID(r["id"]))
               .order_by(m.EvaluationResult.created_at.desc()).first())
        assert res.model == p["model"] != "gemini"  # the configured model's name, not just the provider
    # The earlier run is kept in the history, no longer current.
    assert [h["current"] for h in r["history"]] == [True, False]
    assert r["history"][0]["prompt_version"] == text_evaluator.PROMPT_VERSION


def test_an_older_evaluation_is_shown_as_not_checked(world):
    w = world
    sid = w["X"]["submission"]
    with new_session() as db:  # as stored before quotes were required: no prompt_version
        for res in db.query(m.EvaluationResult):
            res.raw_output = {k: v for k, v in res.raw_output.items() if k not in ("prompt_version", "provenance")}
        db.commit()
    r = w["alice"].get(f"/submissions/{sid}").json()["responses"][0]
    assert r["criteria"][0]["evidence"]["quote_in_answer"] is None and r["provenance"] is None


def test_students_never_see_evidence_reasoning_or_provenance(world):
    w = world
    sid = w["X"]["submission"]
    accept_all(w["alice"], w["X"])
    assert w["alice"].post(f"/submissions/{sid}/publish").status_code == 200
    body = w["sam"].get("/students/me/results")
    assert body.status_code == 200 and body.json()
    for word in ("rationale", "provenance", "evidence", "quote_in_answer", "prompt", "history", "ai_marks"):
        assert word not in body.text, word

"""AI marks are a proposal for exactly what was judged: this answer, this question, this model answer.

The bugs: an answer whose type has no AI evaluator (a calculation, code, a drawing, a choice) got an AI proposal of 0
marks, which could be accepted and published although nothing had judged it. Evaluating while a changed model answer waited
for approval threw the earlier AI marks away. After the approval, AI marks made against the earlier model answer could still
be accepted, evaluating again skipped the answer, and nobody was told.

Every test runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. The world is the one of
test_assessment_access: Alice owns X with Q1a (4 marks) and Q1b (2 marks). Made-up people only."""
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import orchestrator, review_service, submission_service, text_evaluator
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import fake_llm_factory, png
from backend.tests.test_assessment_access import accept_all, world  # noqa: F401 (fixture)
from backend.tests.test_model_answers import aid, answer, approve, edit, everything, publish, sid, upload, view

NEW_ANSWER = "SYN, then SYN-ACK, then ACK, with sequence numbers."
TYPES = {"drawing": ("Draw the handshake.", "see the figure"),
         "calculation": ("Calculate the throughput.", "10 + 5 = 15 and 3 * 4 = 12"),
         "code": ("Explain sorting.", "def f(x):\n    return x;"),
         "choice": ("Pick one.\n(a) UDP\n(b) TCP\n", "b")}


def evaluate(w, **params):
    return w["alice"].post(f"/submissions/{sid(w)}/evaluate", params={"sync": "true", **params})


def review(w, full_id="Q1a", **body):
    return w["alice"].post(f"/responses/{answer(w, full_id)['id']}/review", json=body)


def change_model_answer(w, text=NEW_ANSWER):
    assert edit(w, model_answer=text).status_code == 200 and approve(w).status_code == 200


def correct_text(w, text, full_id="Q1a"):
    assert w["alice"].request("PATCH", f"/responses/{answer(w, full_id)['id']}/text", json={"text": text}).status_code == 200


def marks_and_reviews():
    with new_session() as db:
        return {t.__tablename__: sorted(repr([(c.name, getattr(row, c.key)) for c in t.__table__.columns]) for row in db.query(t))
                for t in (m.CriterionScore, m.EvaluationPlan, m.EvaluationResult, m.Evidence, m.HumanReview, m.AssessmentResult,
                          m.StudentResponse)}


# ---------- answers no AI evaluator exists for ----------
@pytest.fixture(params=TYPES.values(), ids=TYPES.keys())
def unjudged(world, request):
    question, text = request.param
    assert edit(world, text=question).status_code == 200 and approve(world).status_code == 200
    correct_text(world, text)
    assert world["alice"].post(f"/submissions/{sid(world)}/confirm-ocr").status_code == 200
    assert evaluate(world).status_code == 202
    return world


def test_an_answer_nothing_can_judge_gets_no_ai_marks(unjudged):
    r = answer(unjudged)
    assert r["ai_marks"] is None and r["no_evaluator"] and all(c["awarded"] is None for c in r["criteria"])
    assert "EVALUATOR_NOT_IMPLEMENTED" in r["review_reasons"]
    assert view(unjudged)["result"]["ai_total"] is None  # never a total that counts it as 0
    refused = review(unjudged, action="ACCEPT")
    assert refused.status_code == 422 and "no AI evaluator" in refused.json()["detail"]
    assert review(unjudged, "Q1b", action="ACCEPT").status_code == 200
    assert publish(unjudged).status_code == 422  # nobody decided Q1a


@pytest.mark.parametrize("marks", [0, 3])
def test_a_person_decides_its_marks_zero_included(world, marks):
    assert edit(world, text="Draw the handshake.").status_code == 200 and approve(world).status_code == 200
    correct_text(world, "see the figure")
    world["alice"].post(f"/submissions/{sid(world)}/confirm-ocr")
    evaluate(world)
    assert review(world, action="MODIFY", final_marks=marks, comment="Checked on the sheet").status_code == 200
    assert not answer(world)["accepted_failed_evaluation"]
    assert review(world, "Q1b", action="ACCEPT").status_code == 200
    assert publish(world).status_code == 200 and view(world)["result"]["final_total"] == marks + 2


def test_an_answer_that_is_partly_text_is_still_judged(world):
    """MIXED: the text evaluator reads it, and the page says that the drawing was not judged."""
    assert edit(world, text="Draw the handshake.").status_code == 200 and approve(world).status_code == 200
    correct_text(world, "def handshake():\n    return syn;")
    world["alice"].post(f"/submissions/{sid(world)}/confirm-ocr")
    evaluate(world)
    r = answer(world)
    assert r["plan"]["type"] == "MIXED" and r["ai_marks"] == 4 and not r["no_evaluator"]
    assert "EVALUATOR_NOT_IMPLEMENTED" in r["review_reasons"]


def test_an_accepted_zero_from_before_is_pointed_out_and_never_changed(unjudged):
    with new_session() as db:
        db.add(m.HumanReview(response_id=uuid.UUID(answer(unjudged)["id"]), reviewer="Alice", action="ACCEPT", ai_marks=0.0, final_marks=0.0,
                             max_marks=4.0))
        db.commit()
    r = answer(unjudged)
    assert r["accepted_failed_evaluation"] and r["final_marks"] == 0 and r["reviewed"]


def test_marking_by_hand_before_any_evaluation_records_no_ai_total(world):
    """The first stored result of such a sheet used to say that the AI gave 0 in total."""
    new = world["alice"].post(f"/assessments/{aid(world)}/submissions", data={"roll_no": "R070", "student_name": "P"},
                              files={"file": ("s.png", png(44))}).json()["submission_id"]
    assert world["alice"].post(f"/submissions/{new}/process", params={"sync": "true"}).status_code == 202
    r = answer(world, "Q1a", new)
    assert world["alice"].post(f"/responses/{r['id']}/review", json={"action": "MODIFY", "final_marks": 3, "comment": "By hand"}).status_code == 200
    assert view(world, new)["result"]["ai_total"] is None


# ---------- while a change waits for approval ----------
@pytest.mark.parametrize("params", [{}, {"force": "true"}, {"sync": "false", "force": "true"}], ids=["again", "forced", "background"])
@pytest.mark.parametrize("change", ["model answer", "question", "uploaded model answer"])
def test_evaluating_while_a_question_waits_for_approval_keeps_the_ai_marks(world, change, params):
    if change == "uploaded model answer":
        assert upload(world, f"Q1(a) {NEW_ANSWER}\n").status_code == 201
    else:
        assert edit(world, **({"model_answer": NEW_ANSWER} if change == "model answer" else {"text": "Explain UDP."})).status_code == 200
    before = everything(), marks_and_reviews(), view(world)["status"]
    r = evaluate(world, **params)
    assert r.status_code == 409 and "Q1a" in r.json()["detail"] and "Q1b" not in r.json()["detail"]
    assert (everything(), marks_and_reviews(), view(world)["status"]) == before
    assert answer(world)["ai_marks"] == 4

    assert approve(world).status_code == 200 and answer(world)["ai_marks"] == 4  # the approval does not drop them either


def test_new_notes_do_not_stop_an_evaluation(world):
    """Only a question of this sheet does: nothing it is judged against has changed."""
    assert upload(world, "More about windows.", kind="notes").status_code == 201
    assert evaluate(world, force="true").json()["evaluated"] == 2


def test_a_change_after_the_run_has_started_drops_nothing(world):
    """The claim checked the approval; a run in progress checks again for each answer."""
    assert edit(world, model_answer=NEW_ANSWER).status_code == 200
    before = marks_and_reviews()
    with new_session() as db:
        out = orchestrator.evaluate_response(db, uuid.UUID(answer(world)["id"]), llm=fake_llm_factory(), force=True)
        db.commit()
    assert out["status"] == "BLOCKED" and marks_and_reviews() == before


@pytest.mark.parametrize("approved_again", [False, True])
def test_marks_judged_against_a_text_that_changed_meanwhile_are_not_stored(world, approved_again):
    before = marks_and_reviews()
    rid = uuid.UUID(answer(world)["id"])
    judge = fake_llm_factory({"C1": "MISSING", "C2": "MISSING", "C3": "MISSING"})

    def change_it_meanwhile(prompt):
        db.commit()  # SQLite has one writer: let the other request through, as PostgreSQL does
        assert edit(world, model_answer=NEW_ANSWER).status_code == 200
        assert not approved_again or approve(world).status_code == 200
        return judge(prompt)

    with new_session() as db:
        with pytest.raises(orchestrator.StaleEvaluationError):
            orchestrator.evaluate_response(db, rid, llm=change_it_meanwhile, force=True)
        db.rollback()
    assert marks_and_reviews()["criterion_scores"] == before["criterion_scores"]


# ---------- AI marks from before a change ----------
def test_ai_marks_from_before_a_change_are_kept_but_not_accepted(world):
    assert answer(world)["ai_outdated"] == []
    change_model_answer(world)
    r = answer(world)
    assert r["ai_marks"] == 4 and r["ai_outdated"] == ["model answer"] and answer(world, "Q1b")["ai_outdated"] == []
    before = everything()
    refused = review(world, action="ACCEPT")
    assert refused.status_code == 422 and "model answer changed after" in refused.json()["detail"]
    assert everything() == before


def test_evaluating_again_judges_only_what_changed_and_keeps_the_earlier_run(world, monkeypatch):
    change_model_answer(world)
    prompts = []
    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory({"C2": "MISSING"}, calls=prompts))
    out = evaluate(world).json()
    assert out["evaluated"] == 1 and out["skipped"] == 1
    assert len(prompts) == 2 and all(NEW_ANSWER in p for p in prompts)  # two readings of the one answer
    r = answer(world)
    assert r["ai_marks"] == 2 and r["ai_outdated"] == [] and [h["current"] for h in r["history"]] == [True, False]
    assert review(world, action="ACCEPT").status_code == 200
    assert evaluate(world).json()["skipped"] == 2


def test_a_person_may_decide_the_same_marks_as_an_outdated_proposal(world):
    """Modify normally refuses marks equal to the proposal ("use ACCEPT"), which is not possible here."""
    assert review(world, action="MODIFY", final_marks=4, comment="x").status_code == 422
    change_model_answer(world)
    assert review(world, action="MODIFY", final_marks=4, comment="Right by the new answer too").status_code == 200


def test_a_changed_question_counts_too_and_putting_the_text_back_ends_it(world):
    original = answer(world)["question_text"]
    assert edit(world, text="Explain UDP.").status_code == 200 and approve(world).status_code == 200
    assert answer(world)["ai_outdated"] == ["question"]
    assert edit(world, text=original).status_code == 200 and approve(world).status_code == 200
    assert answer(world)["ai_outdated"] == [] and review(world, action="ACCEPT").status_code == 200


def test_an_evaluation_from_before_the_question_was_recorded_is_compared_by_its_model_answer(world):
    with new_session() as db:
        for task in db.query(m.EvaluationTask):
            task.input_ref = {k: v for k, v in task.input_ref.items() if not k.endswith("_sha256")}
        for result in db.query(m.EvaluationResult):
            provenance = {k: v for k, v in result.raw_output["provenance"].items() if k != "question_sha256"}
            result.raw_output = {**result.raw_output, "provenance": provenance}
        db.commit()
    assert edit(world, text="Explain UDP.").status_code == 200 and approve(world).status_code == 200
    assert answer(world)["ai_outdated"] == []  # not known, so not claimed
    change_model_answer(world)
    assert answer(world)["ai_outdated"] == ["model answer"]


# ---------- a person's marks from before a change ----------
def test_marks_decided_before_a_change_still_count_and_the_page_says_what_changed(world):
    accept_all(world["alice"], world["X"])
    assert answer(world)["changed_since_review"] == []
    marks = marks_and_reviews()["human_reviews"]
    change_model_answer(world)
    r = answer(world)
    assert r["changed_since_review"] == ["model answer"] and r["reviewed"] and r["final_marks"] == 4
    assert answer(world, "Q1b")["changed_since_review"] == [] and marks_and_reviews()["human_reviews"] == marks

    assert review(world, action="MODIFY", final_marks=3, comment="Sequence numbers missing").status_code == 200
    assert answer(world)["changed_since_review"] == []
    assert publish(world).status_code == 200


def test_an_uploaded_model_answer_a_question_and_the_answers_text_are_named_too(world):
    accept_all(world["alice"], world["X"])
    original = answer(world)["student_text"]
    assert upload(world, f"Q1(a) {NEW_ANSWER}\n").status_code == 201
    assert edit(world, text="Explain UDP.").status_code == 200 and approve(world).status_code == 200
    correct_text(world, "I do not know.")
    correct_text(world, "I do not know this.")
    assert answer(world)["changed_since_review"] == ["question", "model answer", "answer"]
    correct_text(world, original)
    assert answer(world)["changed_since_review"] == ["question", "model answer"]


def _change(w, what):
    if what == "question":
        assert edit(w, text="Explain UDP.").status_code == 200 and approve(w).status_code == 200
    elif what == "model answer":
        change_model_answer(w)
    else:
        correct_text(w, "I do not know.")


@pytest.mark.parametrize("what", ["question", "model answer", "answer"])
def test_a_result_is_published_only_when_its_marks_were_decided_for_the_present_texts(world, what):
    """It used to be published: the student got 4 marks for an answer that now reads "I do not know."."""
    accept_all(world["alice"], world["X"])
    _change(world, what)
    before = marks_and_reviews()
    refused = publish(world)
    assert refused.status_code == 409 and f"Q1a ({what})" in refused.json()["detail"], refused.text
    assert world["sam"].get("/students/me/results").json() == [] and marks_and_reviews() == before

    # A person may keep the same marks, but has to say so.
    assert review(world, action="MODIFY", final_marks=4, comment="Checked again").status_code == 200
    assert publish(world).status_code == 200
    assert [r["final_total"] for r in world["sam"].get("/students/me/results").json()] == [6]


def test_a_text_that_was_put_back_needs_no_new_decision(world):
    accept_all(world["alice"], world["X"])
    original = answer(world)["student_text"]
    correct_text(world, "A slip.")
    assert publish(world).status_code == 409
    correct_text(world, original)
    assert publish(world).status_code == 200


def test_a_published_result_stays_when_the_model_answer_changes_but_waits_when_published_again(world):
    accept_all(world["alice"], world["X"])
    assert publish(world).status_code == 200
    change_model_answer(world)
    assert [r["final_total"] for r in world["sam"].get("/students/me/results").json()] == [6]
    withdrawn = world["alice"].post(f"/submissions/{world['X']['submission']}/unpublish",
                                    json={"reason": "New model answer", "message": "We are checking your marks again."})
    assert withdrawn.status_code == 200 and publish(world).status_code == 409


# ---------- a review of texts that were changed ----------
REVIEWS = {"accept": {"action": "ACCEPT"}, "modify": {"action": "MODIFY", "final_marks": 3, "comment": "Read it"},
           "reject": {"action": "REJECT", "comment": "Read it"}}


@pytest.mark.parametrize("what", ["question", "model answer", "answer"])
@pytest.mark.parametrize("body", [REVIEWS["modify"], REVIEWS["reject"]], ids=["modify", "reject"])
def test_marks_decided_on_a_page_that_shows_an_earlier_text_are_not_saved(world, what, body):
    """They used to be saved as the newer decision, so nothing said any more that a text had changed."""
    seen = answer(world)["texts_version"]
    _change(world, what)
    before = marks_and_reviews()
    refused = review(world, **body, texts_version=seen)
    assert refused.status_code == 409 and "Reload the page" in refused.json()["detail"], refused.text
    assert marks_and_reviews() == before
    assert answer(world)["texts_version"] != seen
    assert review(world, **body, texts_version=answer(world)["texts_version"]).status_code == 200


@pytest.mark.parametrize("body", REVIEWS.values(), ids=REVIEWS)
def test_marks_are_not_saved_when_the_model_answer_changes_while_they_are_being_saved(world, monkeypatch, body):
    """Also for a client that does not say which texts it showed."""
    hold = review_service._hold_submission_unless_processing

    def changed_meanwhile(db, submission_id):
        db.commit()
        monkeypatch.setattr(review_service, "_hold_submission_unless_processing", hold)
        change_model_answer(world)
        hold(db, submission_id)

    monkeypatch.setattr(review_service, "_hold_submission_unless_processing", changed_meanwhile)
    refused = review(world, **body)
    assert refused.status_code == 409 and "model answer" in refused.json()["detail"], refused.text
    assert not answer(world)["reviewed"] and answer(world)["reviews"] == []


def test_students_are_told_none_of_this(world):
    accept_all(world["alice"], world["X"])
    change_model_answer(world)
    assert review(world, action="MODIFY", final_marks=4, comment="Right by the new model answer too").status_code == 200
    assert publish(world).status_code == 200
    shown = world["sam"].get("/students/me/results").text
    assert "outdated" not in shown and "changed" not in shown and "no_evaluator" not in shown and NEW_ANSWER not in shown


# ---------- evaluated again while a person accepts ----------
def test_accept_never_saves_marks_that_another_evaluation_has_replaced(world, monkeypatch):
    """ACCEPT read 4 marks, then an evaluation that proposes 2 committed: the person accepted neither the 2 nor marks nobody
    proposes any more. The races that need row locks are in test_evaluation_concurrency_postgres.py."""
    rid = uuid.UUID(answer(world)["id"])
    hold = review_service._hold_submission_unless_processing

    def evaluated_meanwhile(db, submission_id):
        db.commit()
        with new_session() as other:
            orchestrator.evaluate_response(other, rid, llm=fake_llm_factory({"C2": "MISSING"}), force=True)
            other.commit()
        hold(db, submission_id)

    monkeypatch.setattr(review_service, "_hold_submission_unless_processing", evaluated_meanwhile)
    refused = review(world, action="ACCEPT")
    assert refused.status_code == 409 and "evaluated again" in refused.json()["detail"], refused.text
    monkeypatch.setattr(review_service, "_hold_submission_unless_processing", hold)
    r = answer(world)
    assert not r["reviewed"] and r["ai_marks"] == 2
    assert review(world, action="ACCEPT").status_code == 200 and answer(world)["final_marks"] == 2


def test_accept_never_saves_marks_for_a_text_that_was_corrected_meanwhile(world, monkeypatch):
    """The AI's 4 marks were for the text before the correction. Nobody has judged the new one."""
    rid = uuid.UUID(answer(world)["id"])
    hold = review_service._hold_submission_unless_processing

    def corrected_meanwhile(db, submission_id):
        db.commit()
        with new_session() as other:
            submission_service.correct_response_text(other, rid, "I do not know.", "system")
            other.commit()
        hold(db, submission_id)

    monkeypatch.setattr(review_service, "_hold_submission_unless_processing", corrected_meanwhile)
    refused = review(world, action="ACCEPT")
    assert refused.status_code == 409 and "has no AI marks" in refused.json()["detail"], refused.text
    r = answer(world)
    assert r["student_text"] == "I do not know." and not r["reviewed"] and r["reviews"] == []


def test_accept_saves_only_the_ai_marks_the_page_showed(world):
    """The page still showed 4 when an evaluation proposed 2: ACCEPT used to save 2, which the person had never seen."""
    rid = uuid.UUID(answer(world)["id"])
    with new_session() as db:
        orchestrator.evaluate_response(db, rid, llm=fake_llm_factory({"C2": "MISSING"}), force=True)
        db.commit()
    before = marks_and_reviews()
    refused = review(world, action="ACCEPT", ai_marks=4)
    assert refused.status_code == 409 and "now proposes 2 marks, not 4" in refused.json()["detail"], refused.text
    assert marks_and_reviews() == before
    assert review(world, action="ACCEPT", ai_marks=2).status_code == 200 and answer(world)["final_marks"] == 2

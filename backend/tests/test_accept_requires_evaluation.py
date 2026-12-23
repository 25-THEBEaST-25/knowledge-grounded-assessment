"""ACCEPT records the AI marks, so it needs an evaluation of the answer's current text."""
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401 (env is a fixture)


def _review(c, rid, **body):
    return c.post(f"/responses/{rid}/review", json=body, headers=F)


def test_accept_before_evaluation_is_refused_and_records_nothing(env):
    sid = submit(env, setup_assessment(env))
    rid = run(env, sid, evaluate="false")["responses"][0]["id"]
    r = _review(env, rid, action="ACCEPT")
    assert r.status_code == 422 and "no AI marks to accept" in r.json()["detail"]
    view = env.get(f"/submissions/{sid}", headers=F).json()
    assert view["responses"][0]["reviews"] == [] and view["result"] is None
    # Marking by hand does not depend on the AI.
    assert _review(env, rid, action="MODIFY", final_marks=2, comment="marked by hand").status_code == 200


def test_accept_after_a_correction_needs_a_new_evaluation(env):
    sid = submit(env, setup_assessment(env))
    rid = run(env, sid)["responses"][0]["id"]
    assert env.patch(f"/responses/{rid}/text", json={"text": "SYN only"}, headers=F).status_code == 200
    assert _review(env, rid, action="ACCEPT").status_code == 422
    env.post(f"/submissions/{sid}/confirm-ocr", headers=F)
    env.post(f"/submissions/{sid}/evaluate?sync=true", headers=F)
    assert _review(env, rid, action="ACCEPT").status_code == 200


def test_an_answer_that_was_not_found_has_no_ai_marks_and_a_person_records_the_zero(env):
    """It used to be possible to ACCEPT 0 here. A failed or blocked evaluation proposes nothing, so a person decides,
    with a reason."""
    from backend.app.services import ocr_service
    from backend.tests.assessment_helpers import GOOD_SHEET, FakeOCR
    ocr_service.set_ocr_backend(FakeOCR(GOOD_SHEET.split("\n")[0]))  # no Q1(b) on the sheet
    missing = next(r for r in run(env, submit(env, setup_assessment(env)))["responses"] if not r["detected"])
    assert missing["plan"]["status"] == "FAILED" and missing["ai_marks"] is None
    r = _review(env, missing["id"], action="ACCEPT")
    assert r.status_code == 422 and "AI evaluation of this answer failed" in r.json()["detail"]
    assert _review(env, missing["id"], action="REJECT", comment="no answer on the sheet").json()["final_marks"] == 0


def test_an_unevaluated_answer_can_be_marked_zero_by_hand(env):
    """ACCEPT is refused here, so MODIFY must not answer "equal to the AI proposal; use ACCEPT"."""
    sid = submit(env, setup_assessment(env))
    rid = run(env, sid, evaluate="false")["responses"][0]["id"]
    r = _review(env, rid, action="MODIFY", final_marks=0, comment="blank page")
    assert r.status_code == 200, r.text
    assert r.json()["final_marks"] == 0


def test_the_old_proposal_can_be_kept_by_hand_after_a_correction(env):
    sid = submit(env, setup_assessment(env))
    answer = run(env, sid)["responses"][0]
    assert env.patch(f"/responses/{answer['id']}/text", json={"text": "fixed typo"}, headers=F).status_code == 200
    r = _review(env, answer["id"], action="MODIFY", final_marks=answer["ai_marks"], comment="typo only")
    assert r.status_code == 200, r.text


def test_modify_to_the_current_proposal_is_still_refused(env):
    answer = run(env, submit(env, setup_assessment(env)))["responses"][0]
    r = _review(env, answer["id"], action="MODIFY", final_marks=answer["ai_marks"], comment="same")
    assert r.status_code == 422 and "use ACCEPT" in r.json()["detail"]

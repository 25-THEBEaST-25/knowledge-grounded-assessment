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


def test_zero_can_be_accepted_for_an_answer_that_was_not_found(env):
    from backend.app.services import ocr_service
    from backend.tests.assessment_helpers import GOOD_SHEET, FakeOCR
    ocr_service.set_ocr_backend(FakeOCR(GOOD_SHEET.split("\n")[0]))  # no Q1(b) on the sheet
    missing = next(r for r in run(env, submit(env, setup_assessment(env)))["responses"] if not r["detected"])
    assert missing["plan"]["status"] == "FAILED"
    assert _review(env, missing["id"], action="ACCEPT").json()["final_marks"] == 0

"""Replacing a rubric whose criteria are already used by graded answers is refused with 409
(not a 500), and every grading/review record is left untouched. Ungraded rubrics stay editable."""
from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401 (env is a fixture)

NEW_CRITERIA = {"criteria": [{"description": "Some new criterion", "max_marks": 4}]}


def _graded_and_reviewed(c):
    aid = setup_assessment(c)
    sid = submit(c, aid)
    view = run(c, sid)
    rid = view["responses"][0]["id"]
    assert c.post(f"/responses/{rid}/review", json={"action": "ACCEPT"}, headers=F).status_code == 200
    item = c.get(f"/assessments/{aid}", headers=F).json()["items"][0]
    return aid, sid, item


def _counts():
    with new_session() as db:
        return {t.__name__: db.query(t).count()
                for t in (m.RubricCriterion, m.Evidence, m.CriterionScore, m.HumanReview, m.Document)}


def test_rubric_edit_after_grading_is_refused_and_history_kept(env):
    aid, sid, item = _graded_and_reviewed(env)
    before_counts, before_view = _counts(), env.get(f"/submissions/{sid}", headers=F).json()

    r = env.patch(f"/assessments/{aid}/subquestions/{item['id']}",
                  json={"text": "changed text", **NEW_CRITERIA}, headers=F)

    assert r.status_code == 409
    assert item["full_id"] in r.json()["detail"]
    assert _counts() == before_counts
    assert env.get(f"/submissions/{sid}", headers=F).json() == before_view
    after = env.get(f"/assessments/{aid}", headers=F).json()["items"][0]
    assert after["rubric"] == item["rubric"] and after["text"] == item["text"]  # whole request rolled back


def test_rubric_document_reupload_after_grading_is_refused(env):
    aid, sid, item = _graded_and_reviewed(env)
    before = _counts()
    r = env.post(f"/assessments/{aid}/documents", data={"kind": "rubric"},
                 files={"file": ("r2.txt", b"Q1(a)\n- Something new (4 marks)\n")}, headers=F)
    assert r.status_code == 409
    assert _counts() == before  # no new document row, nothing deleted


def test_ungraded_rubric_can_still_be_replaced(env):
    aid = setup_assessment(env)
    item = env.get(f"/assessments/{aid}", headers=F).json()["items"][0]
    r = env.patch(f"/assessments/{aid}/subquestions/{item['id']}", json=NEW_CRITERIA, headers=F)
    assert r.status_code == 200
    rubric = env.get(f"/assessments/{aid}", headers=F).json()["items"][0]["rubric"]
    assert [(c["description"], c["max_marks"]) for c in rubric] == [("Some new criterion", 4)]


def test_non_rubric_edits_after_grading_still_work(env):
    aid, _, item = _graded_and_reviewed(env)
    r = env.patch(f"/assessments/{aid}/subquestions/{item['id']}", json={"text": "Clarified wording"}, headers=F)
    assert r.status_code == 200

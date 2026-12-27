"""Roll numbers compare without regard to case, width or surrounding spaces, and keep the form first entered."""
import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.tests.test_assessment_workflow import F, S, env, run, setup_assessment, submit  # noqa: F401 (env fixture)
from backend.tests.assessment_helpers import png


@pytest.mark.parametrize("raw, key", [("R001", "r001"), ("  r001 ", "r001"), ("Ｒ００１", "r001"), ("21CS-Äb7", "21cs-äb7")])
def test_the_key_ignores_case_width_and_spaces(raw, key):
    assert m.roll_key(raw) == key
    assert m.Student(roll_no=raw, name="x").roll_key == key  # set whenever roll_no is set


def test_an_answer_sheet_for_r001_goes_to_the_student_on_record_as_R001(env):
    aid = setup_assessment(env)
    submit(env, aid, roll="R001")
    assert env.post(f"/assessments/{aid}/students/R001/replacement", headers=F,  # a second sheet needs a permission
                    json={"reason": "Page missing", "closes_at": "2099-01-01T10:00:00+00:00"}).status_code == 201
    submit(env, aid, roll=" r001 ", seed=2)
    with new_session() as db:
        (student,) = db.query(m.Student).all()
        assert student.roll_no == "R001"  # the form first entered is kept
        assert db.query(m.Submission).count() == 2


def test_published_results_are_found_whatever_the_case_of_the_roll_number(env):
    """The student account is linked to R001; the sheet was uploaded as r001."""
    aid = setup_assessment(env)
    d = run(env, submit(env, aid, roll="r001"))
    for r in d["responses"]:
        env.post(f"/responses/{r['id']}/review", json={"action": "ACCEPT"}, headers=F)
    assert env.post(f"/submissions/{d['id']}/publish", headers=F).status_code == 200
    assert len(env.get("/students/me/results", headers=S).json()) == 1


@pytest.mark.parametrize("field, value", [("roll_no", "R\x00001"), ("roll_no", "R\n001"), ("student_name", "As\x00ha")])
def test_control_characters_in_roll_numbers_and_names_are_refused(env, field, value):
    aid = setup_assessment(env)
    data = {"roll_no": "R001", "student_name": "Asha", field: value}
    r = env.post(f"/assessments/{aid}/submissions", data=data, files={"file": ("sheet.png", png(1))}, headers=F)
    assert r.status_code == 422 and "control character" in r.text

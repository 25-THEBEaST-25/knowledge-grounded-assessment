"""Text that no database column can hold is refused with 422 and changes nothing.

A NUL made PostgreSQL fail, and half of an emoji (a lone surrogate) every database: HTTP 500, on the public sign-in too.
On SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. Made-up people only."""
import json

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)

BAD = {"nul": "a\x00b", "half an emoji": "a\ud83d b"}
JSON_ROUTES = {
    "review comment": ("POST", "/responses/{r}/review", {"action": "MODIFY", "final_marks": 1, "comment": "BAD"}),
    "answer text": ("PATCH", "/responses/{r}/text", {"text": "BAD"}),
    "unpublish reason": ("POST", "/submissions/{s}/unpublish", {"reason": "BAD", "message": "Checking again"}),
    "unpublish message": ("POST", "/submissions/{s}/unpublish", {"reason": "Wrong line", "message": "BAD"}),
    "question": ("PATCH", "/assessments/{a}/subquestions/{q}", {"text": "BAD"}),
    "model answer": ("PATCH", "/assessments/{a}/subquestions/{q}", {"model_answer": "BAD"}),
    "criterion": ("PATCH", "/assessments/{a}/subquestions/{q}", {"criteria": [{"description": "BAD", "max_marks": 4}]}),
    "reason for other marks": ("PATCH", "/assessments/{a}/subquestions/{q}", {"max_marks": 9, "marks_reason": "BAD"}),
    "title": ("POST", "/assessments", {"subject_code": "CN", "subject_name": "Networks", "title": "BAD"}),
    "roster": ("POST", "/assessments/{a}/students", {"students": [{"roll_no": "R050", "name": "BAD"}]}),
    "removal reason": ("DELETE", "/assessments/{a}/students/R001", {"reason": "BAD"}),
    "instructions": ("PATCH", "/assessments/{a}/student-access", {"instructions": "BAD"}),
    "correction": ("POST", "/assessments/{a}/instructions/corrections", {"instructions": "BAD", "reason": "x", "replacements_until": None}),
    "member": ("POST", "/assessments/{a}/members", {"email": "BAD", "role": "grader"}),
    "sign-in": ("POST", "/auth/login", {"email": "BAD", "password": "BAD"}),
}


def _rows() -> dict:
    with new_session() as db:
        return {t.name: sorted(repr(tuple(r)) for r in db.execute(t.select())) for t in m.Base.metadata.sorted_tables
                if t.name != "sessions"}  # last_seen_at


@pytest.mark.parametrize("bad", BAD.values(), ids=BAD)
def test_every_json_text_is_checked(world, bad):
    x = world["X"]
    ids = {"a": x["id"], "s": x["submission"], "r": x["responses"][0], "q": x["subquestion"]}
    before, answers = _rows(), {}
    for name, (method, url, body) in JSON_ROUTES.items():
        content = json.dumps(body).replace("BAD", json.dumps(bad)[1:-1])
        r = world["alice"].request(method, url.format(**ids), content=content, headers={"Content-Type": "application/json"})
        answers[name] = (r.status_code, "cannot be stored" in r.text)
    assert answers == dict.fromkeys(JSON_ROUTES, (422, True))
    assert _rows() == before


def test_a_nul_in_an_address_or_a_form_is_no_server_error(world):
    a, before = world["X"]["id"], _rows()
    assert world["alice"].request("DELETE", f"/assessments/{a}/students/R0%0001", json={"reason": "Left"}).status_code in (404, 422)
    r = world["alice"].post(f"/assessments/{a}/submissions", data={"roll_no": "R0\x0001"}, files={"file": ("a.png", png(5))})
    assert r.status_code == 422
    assert _rows() == before


def test_ordinary_text_in_any_script_is_kept_as_it_is(world):
    text = "Line one\n\tLine two: \u0939\u093f\u0928\u094d\u0926\u0940, \u03c0 \u2248 3.14, \U0001f600"
    rid = world["X"]["responses"][0]
    r = world["alice"].post(f"/responses/{rid}/review", json={"action": "MODIFY", "final_marks": 1, "comment": text})
    assert r.status_code == 200 and r.json()["reviews"][-1]["comment"] == text

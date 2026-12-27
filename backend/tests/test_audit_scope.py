"""GET /assessments/{id}/audit must only return audit rows for that assessment's own entities."""
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401 (env is a fixture)


def _full_lifecycle(c):
    """One assessment that touches every audited entity type."""
    aid = setup_assessment(c)
    sid = submit(c, aid)
    view = run(c, sid)
    for r in view["responses"]:
        assert c.post(f"/responses/{r['id']}/review", json={"action": "ACCEPT"}, headers=F).status_code == 200
    assert c.post(f"/submissions/{sid}/publish", headers=F).status_code == 200
    return aid


def test_audit_log_is_scoped_to_the_requested_assessment(env):
    a1 = _full_lifecycle(env)
    a2 = env.post("/assessments", json={"subject_code": "OS", "subject_name": "Operating Systems", "title": "Quiz 2"},
                  headers=F).json()["id"]

    a1_rows = env.get(f"/assessments/{a1}/audit", headers=F).json()
    a2_rows = env.get(f"/assessments/{a2}/audit", headers=F).json()

    # a brand-new assessment sees only its own creation and its creator becoming owner, nothing from a1
    assert sorted((r["action"], r["entity_id"]) for r in a2_rows) == [("assessment.created", a2), ("member.added", a2)]
    # a1 keeps its full trail across every entity type, and nothing from a2
    assert {r["entity"] for r in a1_rows} == {"assessment", "document", "submission", "student_response",
                                              "evaluation_plan", "assessment_result"}
    assert {"review.accept", "result.published", "submission.ocr_review_confirmed"} <= {r["action"] for r in a1_rows}
    assert all(r["entity_id"] != a2 for r in a1_rows)


def test_audit_log_includes_subquestion_edits_and_respects_limit(env):
    aid = setup_assessment(env, approve=False)
    other = setup_assessment(env, approve=False)
    sq = env.get(f"/assessments/{aid}", headers=F).json()["items"][0]["id"]
    assert env.patch(f"/assessments/{aid}/subquestions/{sq}", json={"max_marks": 5}, headers=F).status_code == 200

    rows = env.get(f"/assessments/{aid}/audit", headers=F).json()
    assert ("subquestion.edited", sq) in {(r["action"], r["entity_id"]) for r in rows}
    assert not any(r["entity_id"] == other for r in rows)
    latest = env.get(f"/assessments/{aid}/audit", params={"limit": 1}, headers=F).json()
    assert [r["action"] for r in latest] == ["subquestion.edited"]  # newest first, limit honoured

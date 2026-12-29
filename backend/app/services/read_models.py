"""JSON views over the relational trace (submission -> response -> evidence -> marks -> review)."""
from typing import Dict, List

from sqlalchemy import select

from backend.app.db import models as m
from backend.app.services import evaluation_graph, instructions, policy, replacements, review_service, text_evaluator
from backend.app.services.upload_pause import aware


def response_view(db, r: m.StudentResponse) -> Dict:
    sq = db.get(m.SubQuestion, r.subquestion_id)
    marks = review_service.response_marks(db, r)
    plan = db.query(m.EvaluationPlan).filter_by(response_id=r.id, superseded=False).first()
    scores = {s.criterion_id: s for s in db.query(m.CriterionScore).filter_by(response_id=r.id)}
    ev_by_id = {e.id: e for e in db.query(m.Evidence).join(m.EvaluationResult).filter(m.EvaluationResult.response_id == r.id)}
    results = (db.query(m.EvaluationResult).filter_by(response_id=r.id).order_by(m.EvaluationResult.created_at.desc())
               .all())
    result = results[0] if results else None
    raw_by_result = {x.id: (x.raw_output or {}) for x in results}
    criteria = []
    unevaluated = review_service.without_evaluator(plan) or review_service.differing_criteria(plan)  # stored rows are no judgement
    for c in (sq.rubric.criteria if sq.rubric else []):
        s = scores.get(c.id)
        e = ev_by_id.get(s.evidence_id) if s and s.evidence_id else None
        criteria.append({"code": c.code, "description": c.description, "max_marks": c.max_marks,
                         "awarded": s.awarded if s and not unevaluated else None, "flags": s.flags if s else [],
                         "evidence": _evidence_view(e, c.code, raw_by_result.get(e.result_id, {}), r.text) if e else None})
    reviews = db.query(m.HumanReview).filter_by(response_id=r.id).order_by(m.HumanReview.created_at).all()
    band = ("HIGH_CANDIDATE" if marks["overall_confidence"] >= policy.high_threshold()
            else "REVIEW_RECOMMENDED" if marks["overall_confidence"] >= policy.review_threshold() else "REVIEW_MANDATORY")
    return {
        "id": str(r.id), "subquestion": sq.full_id, "question_text": sq.text,
        "model_answer": sq.model_answer.text if sq.model_answer else None,
        "model_answer_empty": not review_service.has_model_answer(sq),
        "student_text": r.text, "detected": r.detected, "extraction_edited": r.extraction_edited,
        "region_ref": r.region_ref, "needs_review": r.needs_review, "review_reasons": r.review_reasons,
        "ocr_confidence": r.ocr_confidence, "mapping_confidence": r.mapping_confidence,
        "evaluator_confidence": marks["evaluator_confidence"], "overall_confidence": marks["overall_confidence"],
        "confidence_band": band, "ai_marks": marks["ai_marks"], "max_marks": marks["max_marks"],
        "final_marks": marks["final_marks"], "reviewed": marks["reviewed"], "criteria": criteria,
        "review_outdated": marks["review_outdated"], "ai_marks_before_limit": marks["ai_marks_before_limit"],
        "ai_outdated": marks["ai_outdated"], "no_evaluator": review_service.without_evaluator(plan),
        "by_rules": plan is not None and any(t.evaluator == "MCQ" and t.status == "DONE" for t in plan.tasks),
        # Sums that do not add up as they were read (arithmetic.py): for the person to check, not a judgement.
        "sums_that_differ": sorted({x for t in (plan.tasks if plan else ()) for x in (t.input_ref or {}).get("sums_that_differ") or ()}),
        "readings": _readings_view(plan, results, r.text), "readings_differ": review_service.differing_criteria(plan),
        "texts_version": review_service.texts_version(sq, r),
        "changed_since_review": review_service.changed_since_review(db, r, sq, reviews[-1] if marks["reviewed"] else None),
        "plan": ({"id": str(plan.id), "type": plan.response_type, "status": plan.status,
                  "tasks": [{"evaluator": t.evaluator, "status": t.status, "reason": t.reason, "attempts": t.attempts,
                             "error": t.error, "started_at": aware(t.started_at), "finished_at": aware(t.finished_at)} for t in plan.tasks]}
                 if plan else None),
        "retrieval": ({"status": result.retrieval_status, "sources": result.retrieved_chunks} if result else None),
        "provenance": ((result.raw_output or {}).get("provenance") if result else None),
        "history": _history(db, r),
        # Flagged so a person can decide it (MODIFY with a comment); it is never changed automatically.
        "accepted_failed_evaluation": review_service.accepted_unjudged(db, r),
        "reviews": [{"reviewer": h.reviewer, "action": h.action, "ai_marks": h.ai_marks, "final_marks": h.final_marks,
                     "max_marks": h.max_marks, "comment": h.comment, "at": aware(h.created_at)} for h in reviews],
    }


def _evidence_view(e: m.Evidence, code: str, raw: Dict, answer: str) -> Dict:
    """What the evaluator said about one criterion, kept in three kinds that must not be confused:
    `text` claims to be the student's own words, checked against the answer (`quote_in_answer`: true, false, or None
    for an evaluation from before quotes were required); `rationale` is model-generated reasoning; `source_refs` name
    the retrieved, faculty-approved passages it relied on."""
    entry = next((c for c in raw.get("criteria", []) if c.get("code") == code), {})
    seen = raw.get("evidence_kind") == "seen"  # a description of the picture (visual_evaluator), not a quote
    checked = "prompt_version" in raw and not seen  # older evaluations asked for a quote or a paraphrase
    return {"status": e.status, "text": e.evidence_text, "confidence": e.confidence, "source_refs": e.source_refs,
            "rationale": entry.get("rationale", ""), "seen": seen, "ocr_quote": raw.get("ocr_quotes", {}).get(code, ""),
            "quote_in_answer": (text_evaluator.quote_in_answer(e.evidence_text, answer)
                                if checked and e.evidence_text.strip() else None)}


def _readings_view(plan, results: List[m.EvaluationResult], answer: str) -> List[Dict]:
    """Both separate readings of the current text, for the person who decides to compare. Empty if it was read once, or not since the
    text was corrected. From the validated output, so a reading that judged a criterion twice shows both."""
    if plan is None or plan.status != "DONE":
        return []
    tasks = {t.id for t in plan.tasks}
    raws = sorted((x.raw_output for x in results if x.task_id in tasks and (x.raw_output or {}).get("reading")),
                  key=lambda raw: raw["reading"])
    return [{"reading": raw["reading"],
             "criteria": [{"code": c["code"], "status": c["status"], "text": c["evidence"], "rationale": c["rationale"],
                           "confidence": c["confidence"], "source_refs": c["source_refs"],
                           "seen": raw.get("evidence_kind") == "seen", "ocr_quote": raw.get("ocr_quotes", {}).get(c["code"], ""),
                           "quote_in_answer": (text_evaluator.quote_in_answer(c["evidence"], answer)
                                               if c["evidence"].strip() and raw.get("evidence_kind") != "seen" else None)}
                          for c in raw["criteria"]]} for raw in raws]


def _history(db, r: m.StudentResponse) -> List[Dict]:
    """Every evaluation run of this answer, newest first: superseded ones stay, for the audit of how a mark came about."""
    plans = (db.query(m.EvaluationPlan).filter_by(response_id=r.id).order_by(m.EvaluationPlan.created_at.desc()).all())
    out = []
    for p in plans:
        task_ids = [t.id for t in p.tasks]
        res = (db.query(m.EvaluationResult).filter(m.EvaluationResult.task_id.in_(task_ids))
               .order_by(m.EvaluationResult.created_at.desc()).first()) if task_ids else None
        prov = (res.raw_output or {}).get("provenance", {}) if res else {}
        out.append({"plan_id": str(p.id), "status": p.status, "current": not p.superseded, "at": aware(p.created_at),
                    "model": prov.get("model") or (res.model if res else None),
                    "prompt_version": prov.get("prompt_version"), "readings_differ": review_service.recorded_differences(p),
                    "workflow": evaluation_graph.recorded_steps(t.input_ref for t in p.tasks),
                    "errors": [t.error for t in p.tasks if t.error][:3]})
    return out


def submission_view(db, sub: m.Submission, include_responses: bool = True) -> Dict:
    st = db.get(m.Student, sub.student_id)
    res = db.query(m.AssessmentResult).filter_by(submission_id=sub.id).first()
    out = {"id": str(sub.id), "assessment_id": str(sub.assessment_id), "student": {"roll_no": st.roll_no, "name": st.name},
           "filename": sub.filename, "status": sub.status, "error": sub.error, "ocr_confidence": sub.ocr_confidence,
           "ocr_review_confirmed": bool(sub.ocr_review_confirmed), "missing_answers": _missing_answers(db, sub),
           "task": instructions.task_view(db, sub), **_replacement(db, sub),
           "result": ({"ai_total": res.ai_total, "final_total": res.final_total, "max_total": res.max_total, "status": res.status,
                       "overall_confidence": res.overall_confidence, "review_required": res.review_required,
                       "flags": res.flags, "published": res.published} if res else None)}
    if include_responses:
        rs = db.query(m.StudentResponse).filter_by(submission_id=sub.id).all()
        out["responses"] = sorted((response_view(db, r) for r in rs), key=lambda x: x["subquestion"])
    return out


def _replacement(db, sub: m.Submission) -> Dict:
    """How this sheet relates to the student's other ones, and whether a new one may still come."""
    by, earlier = replacements.replaced_by(db, sub), replacements.replaces(db, sub)
    permission = None if by else replacements.open_for(db, sub.assessment_id, sub.student_id)
    return {"replaced_by": by and str(by), "replaces": earlier and str(earlier),
            "replacement_open": replacements.view(db.get(m.Assessment, sub.assessment_id), permission)}


_NOT_READ = ("UPLOADED", "PROCESSING", "FAILED")


def _missing_answers(db, sub: m.Submission) -> List[str]:
    """Approved questions whose answer was never read from an already extracted sheet. A replaced sheet stays as it is."""
    return [] if sub.status in _NOT_READ or replacements.replaced_by(db, sub) else review_service.missing_answers(db, sub.id)


def dashboard(db, assessment: m.Assessment) -> Dict:
    """The number of queries is the same for one sheet and for a whole class."""
    subs = db.query(m.Submission).filter_by(assessment_id=assessment.id).all()
    of_assessment = m.Submission.assessment_id == assessment.id
    students = {st.id: st for st in db.query(m.Student).filter(m.Student.id.in_(select(m.Submission.student_id).where(of_assessment)))}
    results = {res.submission_id: res for res in db.query(m.AssessmentResult).join(
        m.Submission, m.Submission.id == m.AssessmentResult.submission_id).filter(of_assessment)}
    questions = {sq.id: sq for sq in db.query(m.SubQuestion).join(m.Question).filter(
        m.Question.assessment_id == assessment.id).options(review_service.WITH_RUBRICS)}
    answers: Dict = {}
    for r in db.query(m.StudentResponse).join(m.Submission, m.Submission.id == m.StudentResponse.submission_id).filter(of_assessment):
        answers.setdefault(r.submission_id, []).append(r)
    in_assessment = select(m.StudentResponse.id).join(m.Submission, m.Submission.id == m.StudentResponse.submission_id).where(of_assessment)
    plans = {p.response_id: p for p in db.query(m.EvaluationPlan).filter(
        m.EvaluationPlan.superseded.is_(False), m.EvaluationPlan.response_id.in_(in_assessment))}
    reviews = {v.response_id: v for v in db.query(m.HumanReview).filter(m.HumanReview.response_id.in_(in_assessment)).order_by(
        m.HumanReview.created_at, m.HumanReview.id)}  # the latest stays: review_service.latest_review()
    replacement = replacements.of_assessment(db, assessment, subs)
    approved = sorted((sq.full_id, sq.id) for sq in questions.values() if sq.approved)

    by_status: Dict[str, int] = {}
    progress: Dict[str, Dict] = {sq.full_id: {"responses": 0, "evaluated": 0, "reviewed": 0, "needs_review": 0} for sq in questions.values()}
    queue, totals, submissions = [], [], []
    for s in subs:
        by_status[s.status] = by_status.get(s.status, 0) + 1
        st, res, mine = students[s.student_id], results.get(s.id), answers.get(s.id, [])
        replaced = replacement[s.id]["replaced_by"] is not None
        have = {r.subquestion_id for r in mine}
        missing = [] if replaced or s.status in _NOT_READ else [name for name, i in approved if i not in have]
        submissions.append({"id": str(s.id), "roll_no": st.roll_no, "name": st.name, "filename": s.filename, "status": s.status,
                            "error": s.error, "missing_answers": missing, **replacement[s.id]})
        if res:
            totals.append({"submission_id": str(s.id), "roll_no": st.roll_no, "name": st.name, "ai_total": res.ai_total,
                           "final_total": res.final_total, "max_total": res.max_total, "status": res.status, "published": res.published,
                           "replaced": replaced})
        if replaced:  # nothing of it is left to mark
            continue
        for r in mine:
            sq, plan, review = questions[r.subquestion_id], plans.get(r.id), reviews.get(r.id)
            reviewed = review is not None and review_service.review_counts(review, review_service.question_maximum(sq) or 0.0)
            p = progress[sq.full_id]
            p["responses"] += 1
            p["evaluated"] += int(plan is not None and plan.status == "DONE")
            p["reviewed"] += int(reviewed)
            p["needs_review"] += int(not reviewed)
            if not reviewed and plan is not None:
                queue.append({"response_id": str(r.id), "submission_id": str(s.id), "roll_no": st.roll_no,
                              "subquestion": sq.full_id, "reasons": r.review_reasons})
    docs = [{"kind": d.kind, "filename": d.filename, "approved": d.approved, "index_status": d.index_status, "version": d.version}
            for d in db.query(m.Document).filter_by(assessment_id=assessment.id)]
    return {"submissions": submissions, "assessment": {"id": str(assessment.id), "title": assessment.title, "status": assessment.status,
                           "is_demo": assessment.is_demo, "subject": assessment.subject.name},
            "documents": docs, "submissions_by_status": by_status, "question_progress": progress,
            "review_queue": queue, "results": totals}

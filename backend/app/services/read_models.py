"""JSON views over the relational trace (submission -> response -> evidence -> marks -> review)."""
from typing import Dict, List

from backend.app.db import models as m
from backend.app.services import evaluation_graph, instructions, policy, replacements, review_service, text_evaluator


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
        "readings": _readings_view(plan, results, r.text), "readings_differ": review_service.differing_criteria(plan),
        "texts_version": review_service.texts_version(sq, r),
        "changed_since_review": review_service.changed_since_review(db, r, sq, reviews[-1] if marks["reviewed"] else None),
        "plan": ({"id": str(plan.id), "type": plan.response_type, "status": plan.status,
                  "tasks": [{"evaluator": t.evaluator, "status": t.status, "reason": t.reason, "attempts": t.attempts,
                             "error": t.error, "started_at": t.started_at, "finished_at": t.finished_at} for t in plan.tasks]}
                 if plan else None),
        "retrieval": ({"status": result.retrieval_status, "sources": result.retrieved_chunks} if result else None),
        "provenance": ((result.raw_output or {}).get("provenance") if result else None),
        "history": _history(db, r),
        # Flagged so a person can decide it (MODIFY with a comment); it is never changed automatically.
        "accepted_failed_evaluation": review_service.accepted_unjudged(db, r),
        "reviews": [{"reviewer": h.reviewer, "action": h.action, "ai_marks": h.ai_marks, "final_marks": h.final_marks,
                     "max_marks": h.max_marks, "comment": h.comment, "at": h.created_at} for h in reviews],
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
        out.append({"plan_id": str(p.id), "status": p.status, "current": not p.superseded, "at": p.created_at,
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


def _missing_answers(db, sub: m.Submission) -> List[str]:
    """Approved questions whose answer was never read from an already extracted sheet. A replaced sheet stays as it is."""
    return [] if sub.status in ("UPLOADED", "PROCESSING", "FAILED") or replacements.replaced_by(db, sub) else review_service.missing_answers(db, sub.id)


def dashboard(db, assessment: m.Assessment) -> Dict:
    subs = db.query(m.Submission).filter_by(assessment_id=assessment.id).all()
    sq_rows = []
    for q in db.query(m.Question).filter_by(assessment_id=assessment.id):
        sq_rows += q.subquestions
    by_status: Dict[str, int] = {}
    for s in subs:
        by_status[s.status] = by_status.get(s.status, 0) + 1
    replaced = {s.id for s in subs if replacements.replaced_by(db, s)}
    progress: Dict[str, Dict] = {sq.full_id: {"responses": 0, "evaluated": 0, "reviewed": 0, "needs_review": 0} for sq in sq_rows}
    queue: List[Dict] = []
    totals = []
    for s in subs:
        st = db.get(m.Student, s.student_id)
        res = db.query(m.AssessmentResult).filter_by(submission_id=s.id).first()
        if res:
            totals.append({"submission_id": str(s.id), "roll_no": st.roll_no, "name": st.name, "ai_total": res.ai_total,
                           "final_total": res.final_total, "max_total": res.max_total, "status": res.status, "published": res.published,
                           "replaced": s.id in replaced})
        if s.id in replaced:  # nothing of it is left to mark
            continue
        for r in db.query(m.StudentResponse).filter_by(submission_id=s.id):
            sq = db.get(m.SubQuestion, r.subquestion_id)
            p = progress.setdefault(sq.full_id, {"responses": 0, "evaluated": 0, "reviewed": 0, "needs_review": 0})
            p["responses"] += 1
            plan = db.query(m.EvaluationPlan).filter_by(response_id=r.id, superseded=False).first()
            p["evaluated"] += int(bool(plan and plan.status == "DONE"))
            reviewed = review_service.response_marks(db, r)["reviewed"]
            p["reviewed"] += int(reviewed)
            if r.needs_review or not reviewed:
                p["needs_review"] += int(not reviewed)
                if not reviewed and plan is not None:
                    queue.append({"response_id": str(r.id), "submission_id": str(s.id), "roll_no": st.roll_no,
                                  "subquestion": sq.full_id, "reasons": r.review_reasons})
    docs = [{"kind": d.kind, "filename": d.filename, "approved": d.approved, "index_status": d.index_status, "version": d.version}
            for d in db.query(m.Document).filter_by(assessment_id=assessment.id)]
    submissions = [{"id": str(s.id), "roll_no": db.get(m.Student, s.student_id).roll_no, "name": db.get(m.Student, s.student_id).name,
                    "filename": s.filename, "status": s.status, "error": s.error,
                    "missing_answers": _missing_answers(db, s), **_replacement(db, s)} for s in subs]
    return {"submissions": submissions, "assessment": {"id": str(assessment.id), "title": assessment.title, "status": assessment.status,
                           "is_demo": assessment.is_demo, "subject": assessment.subject.name},
            "documents": docs, "submissions_by_status": by_status, "question_progress": progress,
            "review_queue": queue, "results": totals}

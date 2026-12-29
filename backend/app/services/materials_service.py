"""Faculty setup: create assessment, ingest question paper / model answers / rubric /
reference docs, review-edit, approve (which triggers RAG indexing)."""
import hashlib
import logging
import os
import re
import uuid
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.db import models as m
from backend.app.services import audit, choice_evaluator, content_lock, rag_service, replacements, review_service, storage, upload_pause
from backend.app.services.document_sandbox import DocumentTooComplexError
from backend.app.services.ingestion_service import (
    ExtractedText, UnsupportedDocumentError, _extract_marks, _extension, extract_text_from_document, read_scans,
)
from backend.app.services.segmentation_service import segment_answers
from backend.app.services.visible_text import has_visible_text

logger = logging.getLogger(__name__)

KINDS = {"question_paper", "model_answer", "rubric", "reference", "notes", "lecture_notes", "pyq"}
REFERENCE_KINDS = ("reference", "notes", "lecture_notes", "pyq")  # whole-document grounding material
_QID = re.compile(r"^(Q\d+)([a-z]?)$")
_CRIT_MARKS = re.compile(r"[\[\(]\s*(\d+(?:\.\d+)?)\s*(?:marks?|m)?\s*[\]\)]|(?<!\d)(\d+(?:\.\d+)?)\s*(?:marks?|m)\b|[-–:]\s*(\d+(?:\.\d+)?)\s*$", re.I)


class MaterialError(ValueError):
    pass


class MaxMarksInUseError(MaterialError):
    """Refused because it would change the maximum marks of a question whose answers are already marked."""


class RubricInUseError(MaterialError):
    """The rubric's criteria are referenced by graded evidence/scores, so it cannot be replaced."""


def max_upload_bytes() -> int:
    return int(float(os.getenv("MAX_UPLOAD_MB", "15")) * 1024 * 1024)


def split_qid(full: str) -> tuple[str, str]:
    mt = _QID.match(full)
    return (mt.group(1), mt.group(2)) if mt else (full, "")


def extract_material_text(filename: str, content: bytes) -> str:
    """Text-layer extraction first; OCR fallback for scanned PDFs. ExtractedText.problems says what was not read."""
    try:
        return extract_text_from_document(filename, content)
    except UnsupportedDocumentError as exc:
        if _extension(filename) != ".pdf" or isinstance(exc.__cause__, DocumentTooComplexError):
            raise
    from backend.app.services.pdf_utils import render_pdf_pages
    try:
        pages = render_pdf_pages(content)
    except ValueError as exc:
        raise UnsupportedDocumentError(str(exc)) from exc
    texts, problems = read_scans(dict(enumerate(pages, start=1)), "Page")
    text = "\n".join(texts.values())
    if not text.strip():
        raise UnsupportedDocumentError("No text found, even with OCR.")
    return ExtractedText.of(text, problems)


def parse_rubric_text(text: str) -> Dict[str, List[Dict]]:
    """Rubric format per question: one criterion per line with its marks, e.g.
    'Q1a' header then '- Defines TCP handshake (2 marks)'. Lines without marks are ignored
    (never guessed). '(partial credit)' in a line allows half marks for PARTIAL."""
    out: Dict[str, List[Dict]] = {}
    for seg in segment_answers(text).segments:
        crits = []
        for line in seg.text.splitlines():
            clean = line.strip(" \t•*-–")
            partial = bool(re.search(r"(?i)\(partial credit\)", clean))
            clean = re.sub(r"(?i)(?<!\s)\s*\(partial credit\)", "", clean)
            mt = _CRIT_MARKS.search(clean)
            if not mt or not clean:
                continue
            marks = float(next(g for g in mt.groups() if g))
            if marks <= 0:
                continue
            desc = clean[:mt.start()].strip(" :-–()[]") or clean
            if len(desc) < 3 or re.fullmatch(r"(?i)(total|max(imum)?)[^a-z]*marks?.*", desc):
                continue
            crits.append({"description": desc, "max_marks": marks, "partial_credit": partial})
        if crits:
            out[seg.question_id] = crits
    return out


def _subject_key(code: str) -> str:
    return "".join(m.roll_key(code).split())


def create_assessment(db: Session, *, subject_code: str, subject_name: str, title: str, actor: str,
                      is_demo: bool = False) -> m.Assessment:
    subject_code, subject_name = subject_code.strip(), subject_name.strip()
    same = [s for s in db.query(m.Subject).order_by(m.Subject.created_at) if _subject_key(s.code) == _subject_key(subject_code)]
    # "CS 301" and "cs301" are one course: two subjects would split its course plan and its attainment.
    subject = (next((s for s in same if s.code == subject_code), None) or next(iter(same), None)
               or m.Subject(code=subject_code, name=subject_name))
    db.add(subject)
    db.flush()
    a = m.Assessment(subject_id=subject.id, title=title, created_by=str(actor), is_demo=is_demo)
    db.add(a)
    db.flush()
    audit.log(db, actor, "assessment.created", "assessment", a.id, {"title": title})
    return a


def _get_subq(db, assessment_id, full_id: str, lock: content_lock.ContentLock) -> m.SubQuestion:
    """The subquestion, created if it is new; a published assessment gets no new questions."""
    qid, key = split_qid(full_id)
    q = db.query(m.Question).filter_by(assessment_id=assessment_id, qid=qid).first()
    if lock and (q is None or db.query(m.SubQuestion.id).filter_by(question_id=q.id, key=key).first() is None):
        lock.refuse(f"its list of questions ({full_id} is not in it)")
    if q is None:
        q = m.Question(assessment_id=assessment_id, qid=qid)
        db.add(q)
        db.flush()
    sq = db.query(m.SubQuestion).filter_by(question_id=q.id, key=key).first()
    if sq is None:
        sq = m.SubQuestion(question_id=q.id, key=key, full_id=full_id)
        db.add(sq)
        db.flush()
    return sq


def _content(sq: m.SubQuestion) -> Dict:
    """What faculty edit of one question, as recorded in the audit log."""
    return {"text": sq.text or "", "max_marks": sq.max_marks,
            "model_answer": sq.model_answer.text if sq.model_answer else None,
            "criteria": review_service.criteria_of(sq)}


def _changes(before: Dict, after: Dict) -> Dict:
    return {k: {"from": before[k], "to": after[k]} for k in before if before[k] != after[k]}


def _refuse_locked_kind(lock: content_lock.ContentLock, kind: str) -> None:
    """Whole kinds of material that would replace what students were shown."""
    if lock and kind in ("question_paper", "pyq"):  # both set the question text and maximum marks
        lock.refuse("its question paper")
    if lock.results_published and kind == "rubric":  # published results list the criteria
        lock.for_rubric().refuse("its rubric")


def add_document(db: Session, assessment: m.Assessment, kind: str, filename: str, content: bytes, actor: str) -> Dict:
    if kind not in KINDS:
        raise MaterialError(f"kind must be one of {sorted(KINDS)}")
    if not content:
        raise MaterialError("Uploaded file is empty.")
    if len(content) > max_upload_bytes():
        raise MaterialError("File exceeds the upload size limit.")
    if len(filename) > 500:  # the column size in db/models.py
        raise MaterialError("File name is too long (at most 500 characters).")
    sha = hashlib.sha256(content).hexdigest()
    existing = db.query(m.Document).filter_by(assessment_id=assessment.id, kind=kind, sha256=sha).first()
    if existing:  # duplicate upload: idempotent, nothing re-parsed
        restored = False
        try:
            if not storage.exists(existing.storage_path):  # same SHA-256 => identical bytes: put the lost file back
                storage.restore(existing.storage_path, content)
                restored = True
        except (OSError, ValueError) as exc:
            logger.exception("Could not restore stored file for document %s", existing.id)
            raise MaterialError(f"The stored copy of '{existing.filename}' is missing and could not be restored "
                                f"({type(exc).__name__}). Nothing was changed; try again.") from exc
        if restored:
            audit.log(db, actor, "document.file_restored", "document", existing.id, {"filename": existing.filename})
        return {"document_id": str(existing.id), "duplicate": True, "items": 0, "restored": restored}
    _refuse_locked_kind(content_lock.current(db, assessment.id), kind)  # before the slow parsing; checked again below
    try:
        text = extract_material_text(filename, content)
    except UnsupportedDocumentError as exc:
        raise MaterialError(str(exc)) from exc
    problems = list(getattr(text, "problems", ()))

    if kind in ("question_paper", "pyq"):
        review_service.hold_submissions(db, assessment.id)  # always before the assessment row, as when publishing
    lock = content_lock.hold(db, assessment.id)
    db.refresh(assessment)  # its status may have changed while the file was parsed
    _refuse_locked_kind(lock, kind)
    ver = 1 + db.query(m.Document).filter_by(assessment_id=assessment.id, kind=kind).count()
    doc = m.Document(assessment_id=assessment.id, kind=kind, filename=filename, sha256=sha, size_bytes=len(content),
                     storage_path=storage.path_for(f"assessments/{assessment.id}", sha, filename), version=ver)
    db.add(doc)
    db.flush()
    items = 0
    touched: List[tuple] = []  # (subquestion, its content before)
    new_max: Dict[str, float] = {}
    if kind in ("question_paper", "pyq"):
        new_max = _paper_marks(db, assessment.id, text)
    if kind in ("question_paper", "model_answer", "pyq"):
        for seg in segment_answers(text).segments:
            question_id, said = (seg.question_id, seg.text.strip()) if kind != "model_answer" else _of_choice(db, assessment.id, seg)
            if not has_visible_text(said):
                continue
            sq = _get_subq(db, assessment.id, question_id, lock)
            touched.append((sq, _content(sq)))
            if kind == "model_answer":
                _refuse_first_answer(lock, sq)
            sq.approved = False
            if kind in ("question_paper", "pyq"):
                sq.text = seg.text.strip()
                sq.max_marks = new_max.get(seg.question_id) or sq.max_marks
                sq.question.text = sq.question.text or ""
            else:
                if sq.model_answer is None:
                    sq.model_answer = m.ModelAnswer(text=said, source_document_id=doc.id, version=ver)
                else:
                    sq.model_answer.text, sq.model_answer.approved = said, False
                    sq.model_answer.version, sq.model_answer.source_document_id = ver, doc.id
            items += 1
    elif kind == "rubric":
        for full_id, crits in parse_rubric_text(text).items():
            sq = _get_subq(db, assessment.id, full_id, lock)
            touched.append((sq, _content(sq)))
            _replace_rubric(db, sq, crits, doc.id)
            sq.approved = False  # students read the criteria with their result: like any other change, it waits for approval
            items += 1
    elif kind in ("reference", "notes", "lecture_notes"):
        items += 1
    upload_pause.before_material_change(db, assessment, actor)
    replacements.interrupt(db, assessment, actor)
    assessment.status = "DRAFT"  # any new material needs (re-)approval
    changes = {sq.full_id: _changes(before, _content(sq)) for sq, before in reversed(touched)}  # a repeated one: its first
    audit.log(db, actor, "document.uploaded", "document", doc.id,
              {"kind": kind, "filename": filename, "items": items, "changes": {k: v for k, v in changes.items() if v},
               **({"problems": problems} if problems else {})})
    db.flush()
    storage.save(f"assessments/{assessment.id}", sha, filename, content)  # last: a refusal above leaves no file
    return {"document_id": str(doc.id), "duplicate": False, "items": items, "problems": problems}


def _of_choice(db: Session, assessment_id, seg) -> tuple:
    """"Q1 (b)" answers part b of question 1, unless question 1 has no parts and lists its options: then (b) is the answer to it."""
    qid, key = split_qid(seg.question_id)
    if len(key) == 1:
        parts = {sq.key: sq for sq in db.query(m.SubQuestion).join(m.Question).filter(m.Question.assessment_id == assessment_id, m.Question.qid == qid)}
        whole = parts.get("")
        if whole is not None and key not in parts and key in choice_evaluator.options(whole.text):
            return qid, f"({key}) {seg.text}".strip()
    return seg.question_id, seg.text.strip()


def _paper_marks(db: Session, assessment_id, text: str) -> Dict[str, float]:
    """The maximum marks a question paper states. Refused if it would change those of a marked question: that needs a
    reason, which an upload cannot give."""
    review_service.hold_submissions(db, assessment_id)
    stated: Dict[str, float] = {}
    for seg in segment_answers(text).segments:
        marks = _extract_marks(seg.marker_line or "") or _extract_marks(seg.text)
        if seg.text.strip() and marks:
            stated[seg.question_id] = marks
    current = (db.query(m.SubQuestion).join(m.Question).filter(m.Question.assessment_id == assessment_id)
               .populate_existing())
    changed = sorted(sq.full_id for sq in current if sq.full_id in stated and sq.max_marks != stated[sq.full_id]
                     and review_service.is_marked(db, sq.id))
    if changed:
        raise MaxMarksInUseError(f"This question paper changes the maximum marks of {', '.join(changed)}, whose answers are "
                                 "already marked. Nothing was uploaded. Change the maximum on the question itself, with a reason.")
    return stated


def _rubric_in_use(db, rubric: m.Rubric) -> bool:
    """True if any evidence or criterion score points at this rubric's criteria (FK is RESTRICT)."""
    ids = [c.id for c in rubric.criteria]
    if not ids:
        return False
    return (db.query(m.CriterionScore.id).filter(m.CriterionScore.criterion_id.in_(ids)).first() is not None
            or db.query(m.Evidence.id).filter(m.Evidence.criterion_id.in_(ids)).first() is not None)


def _replace_rubric(db, sq: m.SubQuestion, crits: List[Dict], source_doc_id=None) -> m.Rubric:
    codes = set()
    for c in crits:
        if c["max_marks"] <= 0:
            raise MaterialError("criterion marks must be positive")
    if sq.rubric is not None and _rubric_in_use(db, sq.rubric):
        raise RubricInUseError(
            f"The rubric for {sq.full_id} is already used by graded answers and cannot be replaced; "
            "existing grades and reviews are kept. Adjust marks through faculty review instead.")
    if sq.max_marks is None and sq.rubric is not None and sq.rubric.criteria and review_service.is_marked(db, sq.id):
        total = review_service.question_maximum(sq)
        if abs(sum(float(c["max_marks"]) for c in crits) - total) > 1e-9:
            raise MaxMarksInUseError(
                f"{sq.full_id} states no maximum marks, so its rubric gives them: {total:g}. This rubric changes the maximum marks "
                f"of {sq.full_id}, whose answers are already marked. Nothing was saved. Set the maximum marks on the question "
                "itself first, with a reason.")
    if sq.rubric is not None:
        db.delete(sq.rubric)
        db.flush()
    rub = m.Rubric(subquestion_id=sq.id, approved=False, source_document_id=source_doc_id)
    for i, c in enumerate(crits):
        code = c.get("code") or f"C{i + 1}"
        if code in codes:
            raise MaterialError(f"duplicate criterion code {code}")
        codes.add(code)
        rub.criteria.append(m.RubricCriterion(code=code, position=i, description=c["description"], max_marks=float(c["max_marks"]),
                                              expected_concepts=c.get("expected_concepts") or [c["description"]],
                                              partial_credit=bool(c.get("partial_credit", False))))
    db.add(rub)
    db.flush()
    db.refresh(sq)
    return rub


def _refuse_first_answer(lock: content_lock.ContentLock, sq: m.SubQuestion) -> None:
    """A question without a model answer was never approved, so students were not shown it. Its first model answer
    would add it, at the next approval, to the questions they are looking at."""
    if (lock.questions_shown or lock.answered) and sq.model_answer is None:
        lock.refuse(f"its list of questions ({sq.full_id} has no model answer and is not shown yet)")


def _normalized(crits: List[Dict]) -> List[Dict]:
    """Criteria as _replace_rubric would store them, comparable with _content()."""
    return [{"code": c.get("code") or f"C{i + 1}", "description": c["description"], "max_marks": float(c["max_marks"]),
             "partial_credit": bool(c.get("partial_credit", False))} for i, c in enumerate(crits)]


def edit_subquestion(db, sq: m.SubQuestion, *, text: Optional[str], max_marks: Optional[float],
                     model_answer: Optional[str], criteria: Optional[List[Dict]], actor: str,
                     marks_reason: Optional[str] = None) -> bool:
    """Save the fields that differ from what is stored; True if any did. The page sends every field on each save, so
    an equal value is not a change: a save without one changes and records nothing, and needs no new approval."""
    if max_marks is not None and max_marks <= 0:
        raise MaterialError("max_marks must be positive")
    assessment = db.get(m.Assessment, sq.question.assessment_id)
    if max_marks is not None:
        review_service.hold_submissions(db, assessment.id)  # always before the assessment row, as when publishing
    lock = content_lock.hold(db, assessment.id)
    db.refresh(assessment)
    db.refresh(sq)  # compare with what is stored now, not with what was read before waiting for the row
    before = _content(sq)
    if model_answer is not None and not has_visible_text(model_answer):
        if sq.model_answer is not None:
            raise MaterialError(f"The model answer of {sq.full_id} cannot be empty: answers are marked against it. "
                                "Nothing was saved.")
        model_answer = None  # there is none yet, and an empty field does not make one
    if text == before["text"]:
        text = None
    if max_marks == before["max_marks"]:
        max_marks = None
    if model_answer == before["model_answer"]:
        model_answer = None
    if criteria is not None and _normalized(criteria) == before["criteria"]:
        criteria = None
    if text is None and max_marks is None and model_answer is None and criteria is None:
        return False

    if lock:  # checked before anything is set
        if text is not None:
            lock.refuse(f"the question text of {sq.full_id}")
        if max_marks is not None:
            lock.refuse(f"the maximum marks of {sq.full_id}")
        if criteria is not None and lock.results_published:
            lock.for_rubric().refuse(f"the rubric of {sq.full_id}")
        if model_answer is not None:
            _refuse_first_answer(lock, sq)
    if max_marks is not None:
        review_service.change_max_marks(db, sq, max_marks, reason=marks_reason, actor=actor)
    if text is not None:
        sq.text = text
    if model_answer is not None:
        if sq.model_answer is None:
            sq.model_answer = m.ModelAnswer(text=model_answer)
        else:
            sq.model_answer.text, sq.model_answer.version = model_answer, sq.model_answer.version + 1
        sq.model_answer.approved = False
    if criteria is not None:
        _replace_rubric(db, sq, criteria)
    sq.approved = False
    upload_pause.before_material_change(db, assessment, actor)
    replacements.interrupt(db, assessment, actor)
    assessment.status = "DRAFT"  # a changed question needs (re-)approval
    audit.log(db, actor, "subquestion.edited", "subquestion", sq.id,
              {"full_id": sq.full_id, "changes": _changes(before, _content(sq))})
    return True


def review_status(db, assessment_id) -> List[Dict]:
    """The number of queries is the same for a short paper and for a long one."""
    rows, marked = [], review_service.marked_questions(db, assessment_id)
    subquestions = selectinload(m.Question.subquestions)
    for q in db.query(m.Question).filter_by(assessment_id=assessment_id).order_by(m.Question.qid).options(
            subquestions.selectinload(m.SubQuestion.model_answer), subquestions.options(review_service.WITH_RUBRICS)):
        for sq in sorted(q.subquestions, key=lambda s: s.full_id):
            issues = []
            if not sq.text.strip():
                issues.append("QUESTION_TEXT_MISSING")
            if sq.model_answer is None:
                issues.append("MODEL_ANSWER_MISSING")
            elif not has_visible_text(sq.model_answer.text):  # saved before empty ones were refused
                issues.append("MODEL_ANSWER_EMPTY")
            if sq.rubric is None or not sq.rubric.criteria:
                issues.append("RUBRIC_MISSING")
            elif sq.max_marks is not None and abs(sum(c.max_marks for c in sq.rubric.criteria) - sq.max_marks) > 1e-9:
                issues.append("RUBRIC_TOTAL_DIFFERS_FROM_MAX_MARKS")
            rows.append({"id": str(sq.id), "full_id": sq.full_id, "text": sq.text, "max_marks": sq.max_marks,
                         "approved": sq.approved, "issues": issues, "marked": sq.id in marked,
                         "model_answer": sq.model_answer.text if sq.model_answer else None,
                         "rubric": [{"code": c.code, "description": c.description, "max_marks": c.max_marks,
                                     "partial_credit": c.partial_credit} for c in sq.rubric.criteria] if sq.rubric else None})
    return rows


def approve_assessment(db: Session, assessment: m.Assessment, actor: str) -> tuple[Dict, Dict[uuid.UUID, str]]:
    """Faculty approval. Items with a missing question/model answer are NOT approved (and so can't be
    graded); a missing rubric is reported, never invented. Then approved material is RAG-indexed. Approving again
    changes nothing. Also returns the text of the reference documents: the caller commits, then gives them to
    share_approved_material()."""
    # Read every reference document BEFORE changing anything: a failure must approve nothing (the caller never commits).
    ref_texts: Dict[uuid.UUID, str] = {}
    not_read: List[tuple] = []
    for d in db.query(m.Document).filter(m.Document.assessment_id == assessment.id, m.Document.kind.in_(REFERENCE_KINDS)):
        try:
            ref_texts[d.id] = extract_material_text(d.filename, storage.read(d.storage_path))
            problems = list(getattr(ref_texts[d.id], "problems", ()))
            if problems:  # it is indexed without these parts, so the approver is told again
                not_read.append((d.filename, problems))
        except Exception as exc:
            logger.exception("Could not read reference document %s for approval", d.id)
            raise MaterialError(
                f"Reference document '{d.filename}' could not be read ({type(exc).__name__}). Nothing was approved; "
                "check that the file is still in storage (and OCR is available for scanned PDFs), then try again."
            ) from exc

    rag = rag_service.get_rag()
    if not any("MODEL_ANSWER_EMPTY" in row["issues"] for row in review_status(db, assessment.id)):  # else refused below
        rag = rag_service.embed_ahead(db, assessment, rag, lambda d: ref_texts[d.id])

    content_lock.hold(db, assessment.id)  # no question changes between reading it here and showing it to students
    db.expire_all()  # what was read above, before waiting for the row, may be outdated
    db.refresh(assessment)  # an edit it waited for returned it to DRAFT; a stale status would leave it there
    if db.scalar(select(m.Document.id).where(m.Document.assessment_id == assessment.id, m.Document.kind.in_(REFERENCE_KINDS),
                                             m.Document.id.not_in(ref_texts)).limit(1)):
        raise MaterialError("A document was uploaded while the approval was being prepared. Nothing was approved. Check it, "
                            "then approve again.")
    rows = review_status(db, assessment.id)
    empty = [row["full_id"] for row in rows if "MODEL_ANSWER_EMPTY" in row["issues"]]
    if empty:
        raise MaterialError(f"The model answer of {', '.join(empty)} is empty. Nothing was approved: write it on the "
                            "question, then approve again.")
    approved, blocked = 0, []
    for row in rows:
        sq = db.get(m.SubQuestion, uuid.UUID(row["id"]))
        if {"QUESTION_TEXT_MISSING", "MODEL_ANSWER_MISSING"} & set(row["issues"]):
            blocked.append({"full_id": sq.full_id, "issues": row["issues"]})
            continue
        sq.approved = True
        sq.question.approved = True
        sq.model_answer.approved = True
        if sq.rubric:
            sq.rubric.approved = True
        if "RUBRIC_MISSING" in row["issues"]:
            blocked.append({"full_id": sq.full_id, "issues": row["issues"], "note": "approved without rubric; cannot be auto-graded"})
        approved += 1
    for d in db.query(m.Document).filter_by(assessment_id=assessment.id):
        d.approved = True
    db.flush()
    if approved == 0:
        raise MaterialError("Nothing can be approved yet: upload a question paper and model answers first.")
    assessment.status = "MATERIALS_APPROVED"
    content_lock.show_questions(db, assessment)  # if the owner shows them and students do not see them yet
    upload_pause.resume_if_over(db, assessment, actor)
    replacements.resume_if_over(db, assessment, actor)

    index = rag_service.index_assessment(db, assessment, rag, lambda d: ref_texts[d.id])
    for d in db.query(m.Document).filter_by(assessment_id=assessment.id):
        d.index_status = index["status"]
    audit.log(db, actor, "assessment.approved", "assessment", assessment.id,
              {"approved": approved, "rag": index["status"], **({"not_read": dict(not_read)} if not_read else {}), **content_lock.shown_now(db, assessment)})
    unread = [{"filename": name, "problems": problems} for name, problems in not_read]
    return {"approved_items": approved, "issues": blocked, "rag": index, **({"not_read": unread} if unread else {})}, ref_texts


def share_approved_material(db: Session, assessment_id: uuid.UUID, ref_texts: Dict[uuid.UUID, str]) -> None:
    """Copy what is approved now to the store of the older one-sheet tool. That store is in memory and has no rollback: call
    this only after the approval was committed, and for one assessment one at a time, so that the newest text ends up last."""
    from backend.app.services.retrieval_service import (
        register_approved_question_material,
        register_approved_reference_material,
    )
    db.expire_all()
    assessment = db.get(m.Assessment, assessment_id)
    subject = assessment.subject.code if assessment.subject else "General"
    for sq in db.query(m.SubQuestion).join(m.Question).filter(m.Question.assessment_id == assessment.id, m.SubQuestion.approved.is_(True)):
        criteria = [{"name": c.code or c.description[:30], "description": c.description, "max_score": c.max_marks}
                    for c in (sq.rubric.criteria if sq.rubric else [])]
        register_approved_question_material(
            assessment_id=str(assessment.id), question_id=sq.full_id, question_text=sq.text, source_file="faculty_portal",
            model_answer=sq.model_answer.text if sq.model_answer else "", rubric={"criteria": criteria} if sq.rubric else {}, subject=subject)
    for d in db.query(m.Document).filter_by(assessment_id=assessment.id, approved=True):
        if d.id in ref_texts:
            register_approved_reference_material(assessment_id=str(assessment.id), content=ref_texts[d.id],
                                                 source_file=d.filename, document_type=d.kind, subject=subject)

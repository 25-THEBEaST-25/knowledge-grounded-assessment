"""Faculty setup: create assessment, ingest question paper / model answers / rubric /
reference docs, review-edit, approve (which triggers RAG indexing)."""
import hashlib
import logging
import os
import re
import uuid
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import audit, rag_service, review_service, storage
from backend.app.services.document_sandbox import DocumentTooComplexError
from backend.app.services.ingestion_service import (
    UnsupportedDocumentError, _extract_marks, _extension, extract_text_from_document,
)
from backend.app.services.segmentation_service import segment_answers

logger = logging.getLogger(__name__)

KINDS = {"question_paper", "model_answer", "rubric", "reference", "notes", "lecture_notes", "pyq"}
REFERENCE_KINDS = ("reference", "notes", "lecture_notes", "pyq")  # whole-document grounding material
_QID = re.compile(r"^(Q\d+)([a-z]?)$")
_CRIT_MARKS = re.compile(r"[\[\(]\s*(\d+(?:\.\d+)?)\s*(?:marks?|m)?\s*[\]\)]|(\d+(?:\.\d+)?)\s*(?:marks?|m)\b|[-–:]\s*(\d+(?:\.\d+)?)\s*$", re.I)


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
    """Text-layer extraction first; OCR fallback for scanned PDFs."""
    try:
        return extract_text_from_document(filename, content)
    except UnsupportedDocumentError as exc:
        if _extension(filename) != ".pdf" or isinstance(exc.__cause__, DocumentTooComplexError):
            raise
    from backend.app.services.ocr_service import extract_text
    from backend.app.services.pdf_utils import render_pdf_pages
    try:
        pages = render_pdf_pages(content)
    except ValueError as exc:
        raise UnsupportedDocumentError(str(exc)) from exc
    text = "\n".join(extract_text(p).text for p in pages)
    if not text.strip():
        raise UnsupportedDocumentError("No text found, even with OCR.")
    return text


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
            clean = re.sub(r"(?i)\s*\(partial credit\)", "", clean)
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


def create_assessment(db: Session, *, subject_code: str, subject_name: str, title: str, actor: str,
                      is_demo: bool = False) -> m.Assessment:
    subject = db.query(m.Subject).filter_by(code=subject_code).first() or m.Subject(code=subject_code, name=subject_name)
    db.add(subject)
    db.flush()
    a = m.Assessment(subject_id=subject.id, title=title, created_by=str(actor), is_demo=is_demo)
    db.add(a)
    db.flush()
    audit.log(db, actor, "assessment.created", "assessment", a.id, {"title": title})
    return a


def _get_subq(db, assessment_id, full_id: str) -> m.SubQuestion:
    qid, key = split_qid(full_id)
    q = db.query(m.Question).filter_by(assessment_id=assessment_id, qid=qid).first()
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
    try:
        text = extract_material_text(filename, content)
    except UnsupportedDocumentError as exc:
        raise MaterialError(str(exc)) from exc

    ver = 1 + db.query(m.Document).filter_by(assessment_id=assessment.id, kind=kind).count()
    doc = m.Document(assessment_id=assessment.id, kind=kind, filename=filename, sha256=sha, size_bytes=len(content),
                     storage_path=storage.save(f"assessments/{assessment.id}", sha, filename, content), version=ver)
    db.add(doc)
    db.flush()
    items = 0
    new_max: Dict[str, float] = {}
    if kind in ("question_paper", "pyq"):
        new_max = _paper_marks(db, assessment.id, text)
    if kind in ("question_paper", "model_answer", "pyq"):
        for seg in segment_answers(text).segments:
            if not seg.text.strip():
                continue
            sq = _get_subq(db, assessment.id, seg.question_id)
            sq.approved = False
            if kind in ("question_paper", "pyq"):
                sq.text = seg.text.strip()
                sq.max_marks = new_max.get(seg.question_id) or sq.max_marks
                sq.question.text = sq.question.text or ""
            else:
                if sq.model_answer is None:
                    sq.model_answer = m.ModelAnswer(text=seg.text.strip(), source_document_id=doc.id, version=ver)
                else:
                    sq.model_answer.text, sq.model_answer.approved = seg.text.strip(), False
                    sq.model_answer.version, sq.model_answer.source_document_id = ver, doc.id
            items += 1
    elif kind == "rubric":
        for full_id, crits in parse_rubric_text(text).items():
            sq = _get_subq(db, assessment.id, full_id)
            _replace_rubric(db, sq, crits, doc.id)
            items += 1
    elif kind in ("reference", "notes", "lecture_notes"):
        items += 1
    assessment.status = "DRAFT"  # any new material needs (re-)approval
    audit.log(db, actor, "document.uploaded", "document", doc.id, {"kind": kind, "filename": filename, "items": items})
    return {"document_id": str(doc.id), "duplicate": False, "items": items}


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


def edit_subquestion(db, sq: m.SubQuestion, *, text: Optional[str], max_marks: Optional[float],
                     model_answer: Optional[str], criteria: Optional[List[Dict]], actor: str,
                     marks_reason: Optional[str] = None) -> m.SubQuestion:
    if max_marks is not None and max_marks <= 0:
        raise MaterialError("max_marks must be positive")
    if max_marks is not None:  # first: it takes the submission rows before anything else is written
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
    audit.log(db, actor, "subquestion.edited", "subquestion", sq.id, {})
    return sq


def review_status(db, assessment_id) -> List[Dict]:
    rows = []
    for q in db.query(m.Question).filter_by(assessment_id=assessment_id).order_by(m.Question.qid):
        for sq in sorted(q.subquestions, key=lambda s: s.full_id):
            issues = []
            if not sq.text.strip():
                issues.append("QUESTION_TEXT_MISSING")
            if sq.model_answer is None:
                issues.append("MODEL_ANSWER_MISSING")
            if sq.rubric is None or not sq.rubric.criteria:
                issues.append("RUBRIC_MISSING")
            elif sq.max_marks is not None and abs(sum(c.max_marks for c in sq.rubric.criteria) - sq.max_marks) > 1e-9:
                issues.append("RUBRIC_TOTAL_DIFFERS_FROM_MAX_MARKS")
            rows.append({"id": str(sq.id), "full_id": sq.full_id, "text": sq.text, "max_marks": sq.max_marks,
                         "approved": sq.approved, "issues": issues, "marked": review_service.is_marked(db, sq.id),
                         "model_answer": sq.model_answer.text if sq.model_answer else None,
                         "rubric": [{"code": c.code, "description": c.description, "max_marks": c.max_marks,
                                     "partial_credit": c.partial_credit} for c in sq.rubric.criteria] if sq.rubric else None})
    return rows


def approve_assessment(db: Session, assessment: m.Assessment, actor: str) -> Dict:
    """Faculty approval. Items with a missing question/model answer are NOT approved (and so can't be
    graded); a missing rubric is reported, never invented. Then approved material is RAG-indexed."""
    # Read every reference document BEFORE changing anything: a failure must approve nothing (the caller
    # never commits) and must not leave entries in the non-transactional in-memory knowledge repository.
    ref_texts: Dict[uuid.UUID, str] = {}
    for d in db.query(m.Document).filter(m.Document.assessment_id == assessment.id, m.Document.kind.in_(REFERENCE_KINDS)):
        try:
            ref_texts[d.id] = extract_material_text(d.filename, storage.read(d.storage_path))
        except Exception as exc:
            logger.exception("Could not read reference document %s for approval", d.id)
            raise MaterialError(
                f"Reference document '{d.filename}' could not be read ({type(exc).__name__}). Nothing was approved; "
                "check that the file is still in storage (and OCR is available for scanned PDFs), then try again."
            ) from exc

    rows = review_status(db, assessment.id)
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

    # Sync with Knowledge Repository for scoped retrieval in evaluation
    from backend.app.services.retrieval_service import (
        register_approved_question_material,
        register_approved_reference_material,
    )
    subj_code = assessment.subject.code if assessment.subject else "General"
    for row in rows:
        sq = db.get(m.SubQuestion, uuid.UUID(row["id"]))
        if sq and sq.approved:
            rubric_dict = (
                {
                    "criteria": [
                        {"name": c.code or c.description[:30], "description": c.description, "max_score": c.max_marks}
                        for c in (sq.rubric.criteria if sq.rubric else [])
                    ]
                }
                if sq.rubric
                else {}
            )
            register_approved_question_material(
                assessment_id=str(assessment.id),
                question_id=sq.full_id,
                model_answer=sq.model_answer.text if sq.model_answer else "",
                rubric=rubric_dict,
                question_text=sq.text,
                source_file="faculty_portal",
                subject=subj_code,
            )

    for d in db.query(m.Document).filter_by(assessment_id=assessment.id):
        if d.id in ref_texts and d.approved:
            register_approved_reference_material(
                assessment_id=str(assessment.id),
                content=ref_texts[d.id],
                source_file=d.filename,
                document_type=d.kind,
                subject=subj_code,
            )

    index = rag_service.index_assessment(db, assessment, rag_service.get_rag(), lambda d: ref_texts[d.id])
    for d in db.query(m.Document).filter_by(assessment_id=assessment.id):
        d.index_status = index["status"]
    audit.log(db, actor, "assessment.approved", "assessment", assessment.id, {"approved": approved, "rag": index["status"]})
    return {"approved_items": approved, "issues": blocked, "rag": index}

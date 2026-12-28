"""The academic year and semester of an assessment or a course plan: short text as faculty enter it. SNAPTIX has no calendar
and suggests nothing. Two terms are the same if both parts are, whatever their case, width or spaces (models.term_key)."""
import unicodedata
from typing import Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import audit, review_service
from backend.app.services.visible_text import has_visible_text

LIMIT = 30


class TermError(ValueError):
    """The term cannot be stored as entered (the API answers 422)."""


def _clean(value: Optional[str], what: str) -> Optional[str]:
    text = (value or "").strip()
    if not text:
        return None
    if not has_visible_text(text) or any(unicodedata.category(ch) in ("Cc", "Cs", "Zl", "Zp") for ch in text):
        raise TermError(f"The {what} contains a character that cannot be used. Nothing was changed.")
    if len(text) > LIMIT or len(m.roll_key(text)) > 90:  # both keys fit in term_key
        raise TermError(f"The {what} has at most {LIMIT} characters. Nothing was changed.")
    return text


def clean(academic_year: Optional[str], semester: Optional[str]) -> Dict[str, Optional[str]]:
    """Nothing entered is None: no year, no semester, or no term at all."""
    return {"academic_year": _clean(academic_year, "academic year"), "semester": _clean(semester, "semester")}


def of(row) -> Dict[str, Optional[str]]:
    return {"academic_year": row.academic_year, "semester": row.semester}


def named(row) -> str:
    """For a message: "2026-27, Semester 5"; "" for no term."""
    return ", ".join(part for part in (row.academic_year, row.semester) if part)


def matches(row, academic_year: Optional[str], semester: Optional[str]) -> bool:
    """For filters: a part that is not given matches everything."""
    return all(not (wanted or "").strip() or m.term_key(wanted, None) == m.term_key(value, None)
               for wanted, value in ((academic_year, row.academic_year), (semester, row.semester)))


def distinct(plans: Iterable[m.CoursePlan]) -> List[Dict]:
    """What plans can be filtered by, the last term first. Each once, as it was first entered."""
    rows = sorted((p for p in plans if p.term_key), key=lambda p: p.created_at)
    first = {}
    for plan in rows:
        first.setdefault(plan.term_key, of(plan))
    return [first[key] for key in sorted(first, reverse=True)]


def set_of_assessment(db: Session, assessment: m.Assessment, actor: audit.Actor, academic_year, semester) -> m.Assessment:
    """Which course plans cover the assessment follows from it. No mark, question or result changes, so nothing locks it."""
    term = clean(academic_year, semester)
    review_service.hold_assessment(db, assessment.id)
    db.refresh(assessment)
    before = of(assessment)
    if term != before:
        assessment.academic_year, assessment.semester = term["academic_year"], term["semester"]
        db.flush()
        audit.log(db, actor, "assessment.term_changed", "assessment", assessment.id, {"from": before, "to": term})
    return assessment

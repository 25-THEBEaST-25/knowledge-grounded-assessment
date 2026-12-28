"""Programmes: a degree programme as one faculty member entered it, so that they can see their own course plans of it together.

Like a plan, a programme is visible to its owner only; two faculty members of one department have a programme each. Seeing
the plans of several faculty members together needs a role that does not exist. The caller commits."""
import unicodedata
from typing import Dict, List

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import audit
from backend.app.services.audit import Actor
from backend.app.services.course_plans import NotFound, PlanConflict, PlanError, _id
from backend.app.services.visible_text import has_visible_text

FIELDS = {"institution": "institution", "department": "department", "name": "name of the programme"}
LIMIT = 200


def _clean(field: str, value: str) -> str:
    text = value.strip()
    if not has_visible_text(text):
        raise PlanError(f"Enter the {FIELDS[field]}. Nothing was changed.")
    if len(text) > LIMIT or len(m.roll_key(text)) > LIMIT + 10:
        raise PlanError(f"The {FIELDS[field]} has at most {LIMIT} characters. Nothing was changed.")
    if any(unicodedata.category(ch) in ("Cc", "Cs", "Zl", "Zp") for ch in text):
        raise PlanError(f"The {FIELDS[field]} contains a character that cannot be stored. Nothing was changed.")
    return text


def owned(db: Session, programme_id, user_id) -> m.Programme:
    row = db.scalar(select(m.Programme).where(m.Programme.id == _id(programme_id, "Programme"), m.Programme.owner_user_id == user_id)
                    .execution_options(populate_existing=True))
    if row is None:
        raise NotFound("Programme not found")
    return row


def _hold(db: Session, programme_id, actor: Actor) -> m.Programme:
    """Take the row until commit, as course_plans._hold does for a plan."""
    db.execute(update(m.Programme).where(m.Programme.id == _id(programme_id, "Programme"), m.Programme.owner_user_id == actor.user_id)
               .values(name=m.Programme.name).execution_options(synchronize_session=False))
    return owned(db, programme_id, actor.user_id)


def fields_of(programme: m.Programme) -> Dict[str, str]:
    return {f: getattr(programme, f) for f in FIELDS}


def view(programme: m.Programme, plans: int) -> Dict:
    return {"id": str(programme.id), **fields_of(programme), "plans": plans}


def count_plans(db: Session, programme_id) -> int:
    return db.scalar(select(func.count()).select_from(m.CoursePlan).where(m.CoursePlan.programme_id == programme_id))


def mine(db: Session, user_id) -> List[Dict]:
    rows = db.execute(select(m.Programme, func.count(m.CoursePlan.id)).outerjoin(m.CoursePlan, m.CoursePlan.programme_id == m.Programme.id)
                      .where(m.Programme.owner_user_id == user_id).group_by(m.Programme.id).order_by(m.Programme.match_key))
    return [view(p, n) for p, n in rows]


def _refuse_duplicate(db: Session, programme: m.Programme) -> None:
    with db.no_autoflush:
        if db.scalar(select(m.Programme.id).where(m.Programme.owner_user_id == programme.owner_user_id,
                                                  m.Programme.match_key == programme.match_key, m.Programme.id != programme.id)):
            raise PlanConflict("You already have this programme. Nothing was changed.")


def create(db: Session, actor: Actor, fields: Dict[str, str]) -> m.Programme:
    row = m.Programme(owner_user_id=actor.user_id, **{f: _clean(f, fields[f]) for f in FIELDS})
    _refuse_duplicate(db, row)
    db.add(row)
    db.flush()
    audit.log(db, actor, "programme.created", "programme", row.id, fields_of(row))
    return row


def change(db: Session, programme_id, actor: Actor, changes: Dict[str, str]) -> m.Programme:
    changes = {f: _clean(f, v) for f, v in changes.items()}
    row = _hold(db, programme_id, actor)
    before = fields_of(row)
    for field, value in changes.items():
        setattr(row, field, value)
    if fields_of(row) != before:
        _refuse_duplicate(db, row)
        db.flush()
        audit.log(db, actor, "programme.changed", "programme", row.id, {"from": before, "to": fields_of(row)})
    return row


def delete(db: Session, programme_id, actor: Actor) -> None:
    """Refused while it has plans: which programme a plan belongs to is never changed as a side effect."""
    row = _hold(db, programme_id, actor)
    plans = count_plans(db, row.id)
    if plans:
        raise PlanConflict(f"{plans} course plan{'s belong' if plans > 1 else ' belongs'} to this programme. Take them out of it on their own "
                           "pages first. Nothing was deleted.")
    audit.log(db, actor, "programme.deleted", "programme", row.id, fields_of(row))
    db.delete(row)
    db.flush()

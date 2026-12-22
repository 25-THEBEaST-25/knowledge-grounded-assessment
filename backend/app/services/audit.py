import uuid
from typing import Dict, List

from sqlalchemy import and_, or_

from backend.app.db import models as m


class Actor(str):
    """Who acted: the display name recorded as a snapshot, plus the account id when an account acted. It is a str, so
    the services that record a name keep working unchanged; audit rows and reviews also store `user_id`."""
    user_id: uuid.UUID | None

    def __new__(cls, name: str, user_id: uuid.UUID | None = None):
        actor = super().__new__(cls, name)
        actor.user_id = user_id
        return actor


def by(user: m.User) -> Actor:
    return Actor(user.name, user.id)


def user_id_of(actor) -> uuid.UUID | None:
    if isinstance(actor, m.User):
        return actor.id
    return getattr(actor, "user_id", None)


def _entity_ids(db, assessment_id) -> Dict[str, List[str]]:
    """Every audited entity that belongs to one assessment, as {entity: [str(id), ...]}."""
    subs = m.Submission.assessment_id == assessment_id
    return {
        "assessment": [str(assessment_id)],
        "document": [str(i) for (i,) in db.query(m.Document.id).filter_by(assessment_id=assessment_id)],
        "subquestion": [str(i) for (i,) in db.query(m.SubQuestion.id).join(m.Question)
                        .filter(m.Question.assessment_id == assessment_id)],
        "submission": [str(i) for (i,) in db.query(m.Submission.id).filter(subs)],
        "student_response": [str(i) for (i,) in db.query(m.StudentResponse.id).join(m.Submission).filter(subs)],
        "evaluation_plan": [str(i) for (i,) in db.query(m.EvaluationPlan.id).join(m.StudentResponse)
                            .join(m.Submission).filter(subs)],
        "assessment_result": [str(i) for (i,) in db.query(m.AssessmentResult.id).join(m.Submission).filter(subs)],
    }


def for_assessment(db, assessment_id, limit: int) -> List[m.AuditLog]:
    """Audit rows for this assessment's own entities only, newest first."""
    scope = [and_(m.AuditLog.entity == entity, m.AuditLog.entity_id.in_(ids))
             for entity, ids in _entity_ids(db, assessment_id).items() if ids]
    return (db.query(m.AuditLog).filter(or_(*scope))
            .order_by(m.AuditLog.created_at.desc()).limit(limit).all())


def log(db, actor, action: str, entity: str, entity_id, payload: dict | None = None) -> None:
    """Append an audit row inside the caller's transaction (commits/rolls back with it). `actor` is a name, an Actor or
    a User; the account id is recorded whenever there is one."""
    name = actor.name if isinstance(actor, m.User) else str(actor or "")
    db.add(m.AuditLog(actor=name or "system", actor_user_id=user_id_of(actor), action=action, entity=entity,
                      entity_id=str(entity_id), payload=payload or {}))

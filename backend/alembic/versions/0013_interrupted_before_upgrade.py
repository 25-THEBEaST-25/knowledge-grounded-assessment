"""Since when student uploads were interrupted, for interruptions from before 0010. Data only, no schema change.

0010 left assessments.uploads_interrupted_at empty for assessments that waited for approval during the upgrade, so their
students would get no time back. The audit log knows it: every change of approved material was recorded, and so was every
change of the upload settings.

Filled only where it is empty, uploads are switched on, and the materials were approved once and wait for approval now:
with the time of the first change of material after the last approval, if uploads were open at that moment and the
deadline had not passed. If the owner set another deadline since, that time counts instead, as it does in the program
(upload_pause.deadline_set_by_owner). Nothing else changes: no deadline, approval or notice. The time is given back when
the owner approves the materials. The rest stays empty, and the upgrade prints both numbers.

Assessments whose questions were hidden before the upgrade are not included: only the owner knows whether that
interrupted anybody. The downgrade changes nothing: the times are true for 0012 as well."""
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

JSON = sa.JSON(none_as_null=True).with_variant(postgresql.JSONB(none_as_null=True), "postgresql")
TIME = sa.DateTime(timezone=True)

a = sa.table("assessments", sa.column("id", sa.Uuid()), sa.column("status", sa.String()),
             sa.column("student_uploads_open", sa.Boolean()), sa.column("uploads_close_at", TIME),
             sa.column("uploads_interrupted_at", TIME))
q = sa.table("questions", sa.column("id", sa.Uuid()), sa.column("assessment_id", sa.Uuid()))
s = sa.table("subquestions", sa.column("id", sa.Uuid()), sa.column("question_id", sa.Uuid()))
d = sa.table("documents", sa.column("id", sa.Uuid()), sa.column("assessment_id", sa.Uuid()))
log = sa.table("audit_logs", sa.column("created_at", TIME), sa.column("action", sa.String()),
               sa.column("entity_id", sa.String()), sa.column("payload", JSON))


def _aware(value):
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value  # SQLite


def _interrupted_since(db, aid, closes_at):
    def rows(ids, *actions):
        return db.execute(sa.select(log.c.created_at, log.c.payload).where(
            log.c.entity_id.in_([str(i) for i in ids]), log.c.action.in_(actions)).order_by(log.c.created_at)).all()

    approvals = rows([aid], "assessment.approved")
    if not approvals:
        return None  # never approved: uploads never worked
    subquestions = db.scalars(sa.select(s.c.id).select_from(s.join(q, s.c.question_id == q.c.id)).where(q.c.assessment_id == aid))
    documents = db.scalars(sa.select(d.c.id).where(d.c.assessment_id == aid))
    changes = [at for at, _ in rows([*subquestions, *documents], "subquestion.edited", "document.uploaded") if at > approvals[-1][0]]
    if not changes:
        return None
    since = changes[0]
    settings = [(at, p or {}) for at, p in rows([aid], "assessment.student_access_changed") if at > since]

    def then(key, now):  # what a setting was at `since`: the first change after it started from that
        return next((p[key]["from"] for _, p in settings if key in p), now)

    deadline = then("uploads_close_at", closes_at)
    deadline = _aware(datetime.fromisoformat(deadline) if isinstance(deadline, str) else deadline)
    if not then("student_uploads_open", True) or (deadline is not None and deadline <= _aware(since)):
        return None  # uploads did not work anyway
    return _aware(max([since, *(at for at, p in settings if "uploads_close_at" in p)]))


def upgrade() -> None:
    if op.get_context().as_sql:  # `alembic upgrade --sql` has no rows to read
        return
    db, filled, left = op.get_bind(), 0, 0
    waiting = db.execute(sa.select(a.c.id, a.c.uploads_close_at).where(
        a.c.student_uploads_open.is_(True), a.c.status != "MATERIALS_APPROVED", a.c.uploads_interrupted_at.is_(None))).all()
    for aid, closes_at in waiting:
        since = _interrupted_since(db, aid, closes_at)
        if since is None:
            left += 1
            continue
        db.execute(a.update().where(a.c.id == aid).values(uploads_interrupted_at=since))
        filled += 1
    if filled:
        print(f"0013: {filled} assessments were interrupted before the upgrade. Their students get the lost time back when the "
              "owner approves the materials.")
    if left:
        print(f"0013: {left} more have student uploads switched on and wait for approval, but uploads did not work before "
              "either, or the audit log does not say since when. Their owners must check the deadline.")


def downgrade() -> None:
    pass

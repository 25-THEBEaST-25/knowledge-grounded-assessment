"""Relational model for the assessment lifecycle.

Traceability chain:
submission -> student_response -> evaluation_plan/task/result -> evidence
-> criterion_score -> human_review -> assessment_result (+ audit_logs).
"""
import unicodedata
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, DateTime, Float, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text,
    UniqueConstraint, Uuid, false, true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates

JsonType = JSON().with_variant(JSONB(), "postgresql")
NullableJson = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")  # None is NULL, not 'null'


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Base(DeclarativeBase):
    pass


class _Row:
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


def fk(target: str, **kw):
    return mapped_column(Uuid, ForeignKey(target, ondelete=kw.pop("ondelete", "CASCADE")), **kw)


class User(_Row, Base):
    """An individual account. Accounts are deactivated, never deleted, so audit rows keep pointing at them."""
    __tablename__ = "users"
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), unique=True)  # stored lower-case
    role: Mapped[str] = mapped_column(String(20))  # admin | faculty | student
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)  # Argon2id; NULL: cannot log in
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def roll_key(roll_no: str) -> str:
    """Roll numbers compare without regard to case, width or surrounding spaces; roll_no keeps the value as entered."""
    return unicodedata.normalize("NFKC", roll_no).strip().casefold()


class Student(_Row, Base):
    __tablename__ = "students"
    roll_no: Mapped[str] = mapped_column(String(50), unique=True)  # as first entered, shown everywhere
    roll_key: Mapped[str | None] = mapped_column(String(100), unique=True, index=True)  # set from roll_no, see below
    name: Mapped[str] = mapped_column(String(200))
    # Linked only by redeeming an invitation issued for this roll number; one account per roll number and back.
    user_id: Mapped[uuid.UUID | None] = fk("users.id", ondelete="SET NULL", nullable=True, unique=True, index=True)

    @validates("roll_no")
    def _keep_roll_key(self, _field, value: str) -> str:
        self.roll_key = roll_key(value)
        return value


class UserSession(_Row, Base):
    """A login. The cookie holds a random token; only its SHA-256 is stored, so a copy of the database logs nobody in."""
    __tablename__ = "sessions"
    user_id: Mapped[uuid.UUID] = fk("users.id", index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # absolute end, whatever the activity
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    user_agent: Mapped[str] = mapped_column(String(200), default="")


class Invite(_Row, Base):
    """Single-use registration code (only its SHA-256 is stored). The role, and for a student the roll number, come from
    the invitation and never from the person registering."""
    __tablename__ = "invites"
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[str] = mapped_column(String(20))  # faculty | student
    roll_no: Mapped[str | None] = mapped_column(String(50), nullable=True)  # student invitations only
    assessment_id: Mapped[uuid.UUID | None] = fk("assessments.id", ondelete="SET NULL", nullable=True)  # why it was allowed
    created_by: Mapped[uuid.UUID] = fk("users.id", ondelete="RESTRICT")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_by: Mapped[uuid.UUID | None] = fk("users.id", ondelete="RESTRICT", nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)  # if set, only this address may register


class PasswordReset(_Row, Base):
    """Single-use code an admin issues when someone has forgotten their password (there is no email service). Only its
    SHA-256 is stored."""
    __tablename__ = "password_resets"
    user_id: Mapped[uuid.UUID] = fk("users.id", ondelete="RESTRICT", index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[uuid.UUID] = fk("users.id", ondelete="RESTRICT")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AssessmentMember(_Row, Base):
    """Who may work on an assessment. Never created automatically for existing assessments: an admin assigns them.
    Owners may do everything; graders evaluate and review, and publish only with can_publish. See api/access.py."""
    __tablename__ = "assessment_members"
    __table_args__ = (UniqueConstraint("assessment_id", "user_id"),)
    assessment_id: Mapped[uuid.UUID] = fk("assessments.id", index=True)
    user_id: Mapped[uuid.UUID] = fk("users.id", ondelete="RESTRICT", index=True)
    role: Mapped[str] = mapped_column(String(20))  # owner | grader
    can_publish: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    added_by: Mapped[uuid.UUID | None] = fk("users.id", ondelete="RESTRICT", nullable=True)


class Subject(_Row, Base):
    __tablename__ = "subjects"
    code: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200))


def term_key(academic_year: str | None, semester: str | None) -> str:
    """Terms compare as roll numbers do, and without regard to repeated spaces. No term is "", so that a unique constraint
    treats it as one value (it would let any number of NULLs through)."""
    parts = [" ".join(roll_key(part or "").split()) for part in (academic_year, semester)]
    return "\n".join(parts) if any(parts) else ""


class _Term:
    """The academic year and semester as faculty entered them (0015), both NULL until they do."""
    academic_year: Mapped[str | None] = mapped_column(String(30), nullable=True)
    semester: Mapped[str | None] = mapped_column(String(30), nullable=True)
    term_key: Mapped[str] = mapped_column(String(200), default="", server_default="")  # set from the two

    @validates("academic_year", "semester")
    def _keep_term_key(self, field, value):
        self.term_key = term_key(**{"academic_year": self.academic_year, "semester": self.semester, field: value})
        return value


class Assessment(_Term, _Row, Base):
    __tablename__ = "assessments"
    subject_id: Mapped[uuid.UUID] = fk("subjects.id", ondelete="RESTRICT", index=True)
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(30), default="DRAFT")  # DRAFT|MATERIALS_APPROVED|OPEN|CLOSED
    created_by: Mapped[str] = mapped_column(String(200), default="")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # What students on the roster see and may do (migration 0007). All off until an owner turns them on.
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    questions_visible: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    student_uploads_open: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    uploads_close_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The questions students see now ({id, text, max_marks}), NULL if none (0009): content_lock.show_questions.
    shown_questions: Mapped[list | None] = mapped_column(NullableJson, nullable=True)
    # Since when open uploads do not work, and whether hidden questions are a cause (0010): services/upload_pause.py.
    uploads_interrupted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    interrupted_by_hiding: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    subject = relationship("Subject")


class AssessmentStudent(_Row, Base):
    """The roster: students assigned an assessment, added by an owner. A row grants a student account only the
    assessment's instructions, its questions when visible, and an upload while uploads are open; never other
    students' work, model answers, rubrics or reference material."""
    __tablename__ = "assessment_students"
    __table_args__ = (UniqueConstraint("assessment_id", "student_id"),)
    assessment_id: Mapped[uuid.UUID] = fk("assessments.id", index=True)
    student_id: Mapped[uuid.UUID] = fk("students.id", ondelete="RESTRICT", index=True)
    added_by: Mapped[uuid.UUID | None] = fk("users.id", ondelete="RESTRICT", nullable=True)


class StudentNotice(_Row, Base):
    """What a student was told about a change by faculty (0009). Only ever added: services/student_notices.py."""
    __tablename__ = "student_notices"
    student_id: Mapped[uuid.UUID] = fk("students.id", ondelete="RESTRICT", index=True)
    assessment_id: Mapped[uuid.UUID] = fk("assessments.id", ondelete="RESTRICT", index=True)
    kind: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)  # as faculty wrote it, shown as plain text
    details: Mapped[dict] = mapped_column(JsonType, default=dict)


class Document(_Row, Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("assessment_id", "kind", "sha256"),)
    assessment_id: Mapped[uuid.UUID] = fk("assessments.id", index=True)
    kind: Mapped[str] = mapped_column(String(30))  # question_paper|model_answer|rubric|reference
    filename: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    storage_path: Mapped[str] = mapped_column(String(1000))  # file bytes live in storage, not the DB
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    index_status: Mapped[str] = mapped_column(String(30), default="NOT_INDEXED")  # RAG indexing state


class Question(_Row, Base):
    __tablename__ = "questions"
    __table_args__ = (UniqueConstraint("assessment_id", "qid"),)
    assessment_id: Mapped[uuid.UUID] = fk("assessments.id", index=True)
    qid: Mapped[str] = mapped_column(String(20))  # e.g. Q1
    text: Mapped[str] = mapped_column(Text, default="")
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    subquestions = relationship("SubQuestion", back_populates="question", cascade="all, delete-orphan")


class SubQuestion(_Row, Base):
    """Gradable unit. A question with no parts has exactly one with key ''."""
    __tablename__ = "subquestions"
    __table_args__ = (UniqueConstraint("question_id", "key"), Index("ix_subq_full", "full_id"))
    question_id: Mapped[uuid.UUID] = fk("questions.id", index=True)
    key: Mapped[str] = mapped_column(String(10), default="")  # a, b, ... or ''
    full_id: Mapped[str] = mapped_column(String(30))  # normalized: Q1a / Q1
    text: Mapped[str] = mapped_column(Text, default="")
    max_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    question = relationship("Question", back_populates="subquestions")
    model_answer = relationship("ModelAnswer", uselist=False, cascade="all, delete-orphan")
    rubric = relationship("Rubric", uselist=False, cascade="all, delete-orphan")


class ModelAnswer(_Row, Base):
    __tablename__ = "model_answers"
    subquestion_id: Mapped[uuid.UUID] = fk("subquestions.id", unique=True)
    text: Mapped[str] = mapped_column(Text)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    source_document_id: Mapped[uuid.UUID | None] = fk("documents.id", ondelete="SET NULL", nullable=True)


class Rubric(_Row, Base):
    """Absent row == rubric MISSING. Never auto-invented as faculty-approved."""
    __tablename__ = "rubrics"
    subquestion_id: Mapped[uuid.UUID] = fk("subquestions.id", unique=True)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    source_document_id: Mapped[uuid.UUID | None] = fk("documents.id", ondelete="SET NULL", nullable=True)
    criteria = relationship("RubricCriterion", back_populates="rubric", cascade="all, delete-orphan",
                            order_by="RubricCriterion.position")


class RubricCriterion(_Row, Base):
    __tablename__ = "rubric_criteria"
    __table_args__ = (UniqueConstraint("rubric_id", "code"),)
    rubric_id: Mapped[uuid.UUID] = fk("rubrics.id", index=True)
    code: Mapped[str] = mapped_column(String(20))  # C1, C2...
    position: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(Text)
    max_marks: Mapped[float] = mapped_column(Float)
    expected_concepts: Mapped[list] = mapped_column(JsonType, default=list)
    partial_credit: Mapped[bool] = mapped_column(Boolean, default=False)  # may PARTIAL earn half? only if True
    rubric = relationship("Rubric", back_populates="criteria")


class Submission(_Row, Base):
    __tablename__ = "submissions"
    __table_args__ = (UniqueConstraint("assessment_id", "student_id", "file_sha256"),)
    assessment_id: Mapped[uuid.UUID] = fk("assessments.id", index=True)
    student_id: Mapped[uuid.UUID] = fk("students.id", index=True)
    filename: Mapped[str] = mapped_column(String(500))
    file_sha256: Mapped[str] = mapped_column(String(64))
    storage_path: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(30), default="UPLOADED")
    # UPLOADED|PROCESSING|EXTRACTED|EVALUATING|EVALUATED|NEEDS_REVIEW|FINAL|FAILED
    ocr_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_review_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # The account that uploaded the sheet (0007); NULL for older rows. NO ACTION, as in 0005: see its docstring.
    submitted_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", ondelete=None, nullable=True, index=True)
    # The questions and instructions it was uploaded for (0011), never changed; NULL for older rows: instructions.task_now.
    task: Mapped[dict | None] = mapped_column(NullableJson, nullable=True)


class ReplacementPermission(_Row, Base):
    """The owner's permission for one student to replace `submission_id` with one new sheet (0012). Never deleted; used once
    `new_submission_id` is set: services/replacements.py."""
    __tablename__ = "replacement_permissions"
    assessment_id: Mapped[uuid.UUID] = fk("assessments.id", ondelete="RESTRICT", index=True)
    student_id: Mapped[uuid.UUID] = fk("students.id", ondelete="RESTRICT", index=True)
    submission_id: Mapped[uuid.UUID] = fk("submissions.id", ondelete="RESTRICT", index=True)
    new_submission_id: Mapped[uuid.UUID | None] = fk("submissions.id", ondelete="RESTRICT", nullable=True, unique=True)
    reason: Mapped[str] = mapped_column(Text)  # the student reads it
    requested: Mapped[bool] = mapped_column(Boolean, default=False)  # faculty asked for the new sheet
    closes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    interrupted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # as on assessments
    interrupted_by_hiding: Mapped[bool] = mapped_column(Boolean, default=False)
    permitted_by: Mapped[uuid.UUID | None] = fk("users.id", ondelete=None, nullable=True, index=True)


class StudentResponse(_Row, Base):
    __tablename__ = "student_responses"
    __table_args__ = (UniqueConstraint("submission_id", "subquestion_id"),)
    submission_id: Mapped[uuid.UUID] = fk("submissions.id", index=True)
    subquestion_id: Mapped[uuid.UUID] = fk("subquestions.id", ondelete="RESTRICT", index=True)
    text: Mapped[str] = mapped_column(Text, default="")
    detected: Mapped[bool] = mapped_column(Boolean, default=True)
    ocr_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    mapping_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    region_ref: Mapped[dict] = mapped_column(JsonType, default=dict)  # {page, bbox}
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    review_reasons: Mapped[list] = mapped_column(JsonType, default=list)
    extraction_edited: Mapped[bool] = mapped_column(Boolean, default=False)  # faculty corrected OCR text


class EvaluationPlan(_Row, Base):
    __tablename__ = "evaluation_plans"
    response_id: Mapped[uuid.UUID] = fk("student_responses.id", index=True)
    response_type: Mapped[str] = mapped_column(String(10))  # TEXT|MATH|CODE|VISUAL|MCQ|MIXED
    status: Mapped[str] = mapped_column(String(20), default="PENDING")  # PENDING|RUNNING|DONE|FAILED
    superseded: Mapped[bool] = mapped_column(Boolean, default=False)
    tasks = relationship("EvaluationTask", back_populates="plan", cascade="all, delete-orphan")


class EvaluationTask(_Row, Base):
    __tablename__ = "evaluation_tasks"
    plan_id: Mapped[uuid.UUID] = fk("evaluation_plans.id", index=True)
    evaluator: Mapped[str] = mapped_column(String(20))  # TEXT now; MATH/CODE/VISUAL pending
    reason: Mapped[str] = mapped_column(Text)
    input_ref: Mapped[dict] = mapped_column(JsonType, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="PENDING")  # PENDING|RUNNING|DONE|FAILED|NOT_IMPLEMENTED
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    plan = relationship("EvaluationPlan", back_populates="tasks")


class EvaluationResult(_Row, Base):
    __tablename__ = "evaluation_results"
    task_id: Mapped[uuid.UUID] = fk("evaluation_tasks.id", index=True)
    response_id: Mapped[uuid.UUID] = fk("student_responses.id", index=True)
    raw_output: Mapped[dict] = mapped_column(JsonType, default=dict)
    model: Mapped[str] = mapped_column(String(100), default="")
    retrieval_status: Mapped[str] = mapped_column(String(30), default="NOT_ATTEMPTED")  # USED|UNAVAILABLE|NO_MATCH|NOT_ATTEMPTED
    retrieved_chunks: Mapped[list] = mapped_column(JsonType, default=list)  # source refs shown to faculty


class Evidence(_Row, Base):
    __tablename__ = "evidence"
    result_id: Mapped[uuid.UUID] = fk("evaluation_results.id", index=True)
    criterion_id: Mapped[uuid.UUID] = fk("rubric_criteria.id", ondelete="RESTRICT", index=True)
    status: Mapped[str] = mapped_column(String(20))  # SATISFIED|PARTIAL|MISSING|INCORRECT|UNCERTAIN
    evidence_text: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    source_refs: Mapped[list] = mapped_column(JsonType, default=list)
    region_ref: Mapped[dict] = mapped_column(JsonType, default=dict)


class CriterionScore(_Row, Base):
    __tablename__ = "criterion_scores"
    __table_args__ = (UniqueConstraint("response_id", "criterion_id"),)  # blocks double-awarding
    response_id: Mapped[uuid.UUID] = fk("student_responses.id", index=True)
    criterion_id: Mapped[uuid.UUID] = fk("rubric_criteria.id", ondelete="RESTRICT", index=True)
    evidence_id: Mapped[uuid.UUID | None] = fk("evidence.id", ondelete="SET NULL", nullable=True)
    awarded: Mapped[float] = mapped_column(Float)
    max_marks: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    flags: Mapped[list] = mapped_column(JsonType, default=list)


class HumanReview(_Row, Base):
    """Append-only. The AI result is never overwritten; latest review wins for final marks."""
    __tablename__ = "human_reviews"
    response_id: Mapped[uuid.UUID] = fk("student_responses.id", index=True)
    reviewer: Mapped[str] = mapped_column(String(200))  # the name at the time: a snapshot, never updated
    # The account that reviewed. NULL for reviews from before accounts (the former shared key identified nobody).
    reviewer_user_id: Mapped[uuid.UUID | None] = fk("users.id", ondelete=None, nullable=True, index=True)  # NO ACTION
    action: Mapped[str] = mapped_column(String(10))  # ACCEPT|MODIFY|REJECT
    ai_marks: Mapped[float | None] = mapped_column(Float, nullable=True)  # None: the AI proposed no marks
    final_marks: Mapped[float] = mapped_column(Float)
    # The question's maximum these marks were given out of (0008). NULL for a review from before it was recorded.
    max_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    comment: Mapped[str] = mapped_column(Text, default="")


class AssessmentResult(_Row, Base):
    __tablename__ = "assessment_results"
    submission_id: Mapped[uuid.UUID] = fk("submissions.id", unique=True)
    ai_total: Mapped[float | None] = mapped_column(Float, nullable=True)  # None: an answer has no AI proposal
    final_total: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_total: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(20), default="AI_PROPOSED")  # AI_PROPOSED|UNDER_REVIEW|FINAL
    overall_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    review_required: Mapped[bool] = mapped_column(Boolean, default=True)
    flags: Mapped[list] = mapped_column(JsonType, default=list)
    published: Mapped[bool] = mapped_column(Boolean, default=False)  # visible to student only after faculty finalize


PO_METHODS = ("weighted_mean", "scaled_strength")


class Programme(_Row, Base):
    """A degree programme as one faculty member entered it, to see their own course plans of it together (0015)."""
    __tablename__ = "programmes"
    __table_args__ = (UniqueConstraint("owner_user_id", "match_key"),
                      UniqueConstraint("id", "owner_user_id"))  # so that course_plans can refer to both together
    owner_user_id: Mapped[uuid.UUID] = fk("users.id", ondelete="RESTRICT")
    institution: Mapped[str] = mapped_column(String(200))
    department: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(200))
    match_key: Mapped[str] = mapped_column(String(640))  # set from the three, compared as terms are

    @validates("institution", "department", "name")
    def _keep_match_key(self, field, value: str) -> str:
        parts = {f: getattr(self, f) for f in ("institution", "department", "name")} | {field: value}
        self.match_key = "\n".join(" ".join(roll_key(p or "").split()) for p in parts.values())
        return value


class CoursePlan(_Term, _Row, Base):
    """One faculty member's outcomes, mappings and attainment rule for one subject in one term (0014, 0015). It belongs to a person because
    subjects are shared by code between faculty who must not see or change each other's work. Attainment is calculated
    from it when asked for and stored nowhere."""
    __tablename__ = "course_plans"
    __table_args__ = (
        UniqueConstraint("subject_id", "owner_user_id", "term_key"),
        ForeignKeyConstraint(["programme_id", "owner_user_id"], ["programmes.id", "programmes.owner_user_id"],
                             ondelete="RESTRICT"),  # the owner's own programme
        CheckConstraint("po_method IN ('weighted_mean', 'scaled_strength')", name="ck_course_plans_po_method"),
        CheckConstraint("co_target_level > 0 AND co_target_level <= 3", name="ck_course_plans_co_target_level"),  # or NULL
        CheckConstraint("po_target_level > 0 AND po_target_level <= 3", name="ck_course_plans_po_target_level"),
        CheckConstraint(  # all or none, and in order; each IS NOT NULL is needed: a CHECK accepts NULL as an answer
            "(target_percent IS NULL AND level1_percent IS NULL AND level2_percent IS NULL AND level3_percent IS NULL) OR "
            "(target_percent IS NOT NULL AND level1_percent IS NOT NULL AND level2_percent IS NOT NULL "
            "AND level3_percent IS NOT NULL AND target_percent > 0 AND target_percent <= 100 AND level1_percent > 0 "
            "AND level1_percent < level2_percent AND level2_percent < level3_percent AND level3_percent <= 100)",
            name="ck_course_plans_rule"),
    )
    subject_id: Mapped[uuid.UUID] = fk("subjects.id", ondelete="RESTRICT")
    owner_user_id: Mapped[uuid.UUID] = fk("users.id", ondelete="RESTRICT", index=True)
    # The attainment rule. All NULL until faculty enter it: SNAPTIX suggests no values.
    target_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    level1_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    level2_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    level3_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    programme_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    po_method: Mapped[str | None] = mapped_column(String(30), nullable=True)  # PO_METHODS; NULL until faculty choose
    # The level each CO, and each PO and PSO, should reach (0017). NULL: nothing is judged against a target.
    co_target_level: Mapped[float | None] = mapped_column(Float, nullable=True)
    po_target_level: Mapped[float | None] = mapped_column(Float, nullable=True)


class AssessmentWeight(_Row, Base):
    """How much an assessment counts in a plan's CO levels, beside the others (0017). A plan without any counts all marks
    together. It goes with its plan and its assessment."""
    __tablename__ = "assessment_weights"
    __table_args__ = (UniqueConstraint("plan_id", "assessment_id"),
                      CheckConstraint("weight > 0 AND weight <= 100", name="ck_assessment_weights_weight"))
    plan_id: Mapped[uuid.UUID] = fk("course_plans.id")
    assessment_id: Mapped[uuid.UUID] = fk("assessments.id", index=True)
    weight: Mapped[float] = mapped_column(Float)


class _Coded:
    """An outcome's code, used once in a plan. Codes compare as roll numbers do; code keeps the value as entered."""
    code: Mapped[str] = mapped_column(String(20))
    code_key: Mapped[str] = mapped_column(String(100))  # set from code

    @validates("code")
    def _keep_code_key(self, _field, value: str) -> str:
        self.code_key = roll_key(value)
        return value


class CourseOutcome(_Coded, _Row, Base):
    __tablename__ = "course_outcomes"
    __table_args__ = (UniqueConstraint("plan_id", "code_key"),
                      UniqueConstraint("id", "plan_id"))  # so that question_outcomes can refer to both together
    plan_id: Mapped[uuid.UUID] = fk("course_plans.id")
    description: Mapped[str] = mapped_column(Text)


class ProgrammeOutcome(_Coded, _Row, Base):
    __tablename__ = "programme_outcomes"
    __table_args__ = (UniqueConstraint("plan_id", "code_key"),
                      CheckConstraint("kind IN ('PO', 'PSO')", name="ck_programme_outcomes_kind"))
    plan_id: Mapped[uuid.UUID] = fk("course_plans.id")
    kind: Mapped[str] = mapped_column(String(10))  # PO | PSO
    description: Mapped[str] = mapped_column(Text)


class OutcomeMapping(_Row, Base):
    """How strongly a course outcome supports a programme outcome, as entered by faculty."""
    __tablename__ = "outcome_mappings"
    __table_args__ = (UniqueConstraint("course_outcome_id", "programme_outcome_id"),
                      CheckConstraint("strength IN (1, 2, 3)", name="ck_outcome_mappings_strength"))
    course_outcome_id: Mapped[uuid.UUID] = fk("course_outcomes.id")
    programme_outcome_id: Mapped[uuid.UUID] = fk("programme_outcomes.id", index=True)
    strength: Mapped[int] = mapped_column(Integer)  # 1 | 2 | 3


class QuestionOutcome(_Row, Base):
    """The one course outcome a question assesses in a plan. It goes with its question."""
    __tablename__ = "question_outcomes"
    __table_args__ = (UniqueConstraint("subquestion_id", "plan_id"),
                      ForeignKeyConstraint(["course_outcome_id", "plan_id"], ["course_outcomes.id", "course_outcomes.plan_id"],
                                           ondelete="CASCADE"))  # an outcome of this plan, never of another
    subquestion_id: Mapped[uuid.UUID] = fk("subquestions.id")
    plan_id: Mapped[uuid.UUID] = fk("course_plans.id", index=True)
    course_outcome_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)


class AuditLog(_Row, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_entity_id_created_at", "entity_id", "created_at"),)  # the history of one thing
    actor: Mapped[str] = mapped_column(String(200))  # the name at the time: a snapshot, never updated
    # The account that acted. NULL for the command line, the system, and rows from before accounts existed.
    actor_user_id: Mapped[uuid.UUID | None] = fk("users.id", ondelete=None, nullable=True, index=True)  # NO ACTION
    action: Mapped[str] = mapped_column(String(80))
    entity: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JsonType, default=dict)

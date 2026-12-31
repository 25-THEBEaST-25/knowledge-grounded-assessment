"""Writes docs/database.md from the SQLAlchemy models: every table, column and foreign key. From the repository root:

    python -m backend.tests.schema_reference

test_schema_reference.py fails when the file is out of date. That the migrations create the same schema is tested elsewhere
(test_migrations.py)."""
from pathlib import Path

from sqlalchemy import UniqueConstraint

from backend.app.db.models import Base

FILE = Path(__file__).resolve().parents[2] / "docs" / "database.md"
GROUPS = [
    ("Accounts", ("users", "students", "sessions", "invites", "password_resets")),
    ("Assessment and its material", ("subjects", "assessments", "assessment_members", "documents", "questions", "subquestions",
                                     "model_answers", "rubrics", "rubric_criteria")),
    ("Students of an assessment and their sheets", ("assessment_students", "student_notices", "replacement_permissions", "submissions",
                                                    "student_responses")),
    ("Evaluation, decision and result", ("evaluation_plans", "evaluation_tasks", "evaluation_results", "evidence", "criterion_scores",
                                         "human_reviews", "assessment_results")),
    ("Outcome-based education", ("programmes", "course_plans", "course_outcomes", "programme_outcomes", "outcome_mappings", "assessment_weights",
                                 "question_outcomes")),
    ("Audit", ("audit_logs",)),
]
HEAD = """# Database reference and ER diagrams

Generated from the models (`backend/app/db/models.py`) by `python -m backend.tests.schema_reference`; do not edit it by hand. A test
fails when it is out of date. What the tables are for, and the rules the schema enforces, is in
[architecture.md](architecture.md#4-database-layer-and-important-entities).

- Every table has a UUID `id` and `created_at`; the diagrams leave them out.
- `||--o{` one to many; `|o--o{` the same, but the reference may be empty; `||--o|` and `|o--o|` at most one.
- A table of another group is shown without its columns.
"""


def _type(column) -> str:
    return type(column.type).__name__.lower().replace("nullablejson", "json")


def _alone(table, columns) -> bool:
    """At most one row of `table` for each value of `columns`."""
    sets = [{c.name for c in x.columns} for x in table.constraints if isinstance(x, UniqueConstraint)]
    sets += [{c.name for c in i.columns} for i in table.indexes if i.unique and not i.dialect_options["postgresql"].get("where")]
    return any(c.unique for c in columns) or {c.name for c in columns} in sets


def _references(table):
    """(columns, table referred to, rule): one per foreign key, also where a key has two columns."""
    keys = sorted(table.foreign_key_constraints, key=lambda k: [table.columns.keys().index(c.name) for c in k.columns])
    return [(list(k.columns), k.referred_table.name, k.ondelete) for k in keys]


def render() -> str:
    tables = Base.metadata.tables
    grouped = [name for _, names in GROUPS for name in names]
    if sorted(grouped) != sorted(tables):
        raise ValueError(f"GROUPS and the models differ: {sorted(set(grouped) ^ set(tables))}")
    out = [HEAD, f"\n{len(tables)} tables.\n"]
    for title, names in GROUPS:
        out.append(f"\n## {title}\n\n```mermaid\nerDiagram\n")
        for name in names:
            for columns, target, _ in _references(tables[name]):
                line = ("|o" if any(c.nullable for c in columns) else "||") + "--" + ("o|" if _alone(tables[name], columns) else "o{")
                out.append(f'    {target} {line} {name} : "{", ".join(c.name for c in columns)}"\n')
        for name in names:
            columns = [c for c in tables[name].columns if c.name not in ("id", "created_at")]
            out.append(f"    {name} {{\n" + "".join(
                f"        {_type(c)} {c.name}{' FK' if c.foreign_keys else ''}{' UK' if _alone(tables[name], [c]) and not c.foreign_keys else ''}\n"
                for c in columns) + "    }\n")
        out.append("```\n\n| Table | May be empty | References (when the other row is deleted) |\n| --- | --- | --- |\n")
        for name in names:
            empty = ", ".join(f"`{c.name}`" for c in tables[name].columns if c.nullable) or "–"
            refs = ", ".join(f"`{', '.join(c.name for c in columns)}` → `{target}` ({(rule or 'no action').lower()})" for columns, target, rule in _references(tables[name])) or "–"
            out.append(f"| `{name}` | {empty} | {refs} |\n")
    return "".join(out)


if __name__ == "__main__":
    FILE.write_text(render())

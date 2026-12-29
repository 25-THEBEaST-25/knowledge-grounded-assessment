"""Administration commands. Run from the repository root:

    backend/.venv312/bin/python -m backend.app.cli create-admin --email you@college.edu --name "Your Name"
    backend/.venv312/bin/python -m backend.app.cli invite --by you@college.edu --role faculty [--email them@college.edu]
    backend/.venv312/bin/python -m backend.app.cli check-answers
    backend/.venv312/bin/python -m backend.app.cli check-marks
    backend/.venv312/bin/python -m backend.app.cli check-results

They use the database DATABASE_URL names (the local SQLite file when it is unset). check-answers, check-marks and
check-results only read it; the others write to it, and it must already be migrated
(`alembic -c backend/alembic.ini upgrade head`). The password is
asked for twice without echo, or read from standard input with --password-stdin; it is never accepted as an argument,
where it would land in the shell history."""
import argparse
import getpass
import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from backend.app.project_env import load_project_env


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


def _head_revision() -> str:
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def _read_password(from_stdin: bool) -> str | None:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("Password (at least 15 characters): ")
    if getpass.getpass("Same password again: ") != first:
        print("error: the two passwords differ", file=sys.stderr)
        return None
    return first


def create_admin(args) -> int:
    from backend.app.api.accounts import normalize_email
    from backend.app.db import models as m
    from backend.app.db.session import get_engine, new_session
    from backend.app.services import audit, passwords, sessions

    email, name = normalize_email(args.email), args.name.strip()
    if "@" not in email or len(email) > 320:
        return _fail("give a valid email address")
    if not name or len(name) > 200:
        return _fail("give a name of 1 to 200 characters")

    engine = get_engine()
    tables = inspect(engine).get_table_names()
    current = None
    if "alembic_version" in tables:
        with engine.connect() as c:
            current = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
    head = _head_revision()
    if current != head:
        return _fail(f"the database is at revision {current or 'none'}, not {head}. Back it up, then run "
                     "`alembic -c backend/alembic.ini upgrade head` first. Nothing was changed.")

    print(f"Database: {engine.url.render_as_string(hide_password=True)}")
    with new_session() as db:
        if db.query(m.User).filter_by(email=email).first() is not None:
            return _fail("an account with this email already exists. Nothing was changed.")
    if not args.yes and input(f"Create admin account {email}? [y/N] ").strip().lower() != "y":
        return _fail("cancelled. Nothing was changed.")

    password = _read_password(args.password_stdin)
    if password is None:
        return 1
    try:
        passwords.check_policy(password, email=email, name=name)
    except passwords.PasswordPolicyError as exc:
        return _fail(f"{exc} Nothing was changed.")

    with new_session() as db:
        user = m.User(email=email, name=name, role="admin", password_hash=passwords.hash_password(password),
                      is_active=True, password_changed_at=sessions.now())
        db.add(user)
        db.flush()
        audit.log(db, "command line", "user.admin_created", "user", user.id, {"email": email})
        db.commit()
    print(f"Admin account created for {email}.")
    return 0


def _migrated_engine():
    from backend.app.db.session import get_engine
    engine = get_engine()
    current = None
    if "alembic_version" in inspect(engine).get_table_names():
        with engine.connect() as c:
            current = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
    head = _head_revision()
    if current != head:
        print(f"error: the database is at revision {current or 'none'}, not {head}. Back it up, then run "
              "`alembic -c backend/alembic.ini upgrade head` first. Nothing was changed.", file=sys.stderr)
        return None
    return engine


def invite(args) -> int:
    """Create an invitation as an existing admin and print its code once. Hand it over in person or by a private
    message: whoever has it can create the account."""
    from backend.app.api.accounts import normalize_email
    from backend.app.db import models as m
    from backend.app.db.session import new_session
    from backend.app.services import invitations

    engine = _migrated_engine()
    if engine is None:
        return 1
    print(f"Database: {engine.url.render_as_string(hide_password=True)}")
    with new_session() as db:
        admin = db.query(m.User).filter_by(email=normalize_email(args.by), role="admin", is_active=True).first()
        if admin is None:
            return _fail("--by must be the email of an active admin. Nothing was changed.")
        try:
            inv, code = invitations.create_invite(db, admin, role=args.role, roll_no=args.roll_no, email=args.email,
                                                  hours=args.hours)
        except (invitations.AccountError, invitations.NotAllowed, invitations.Conflict) as exc:
            return _fail(f"{exc} Nothing was changed.")
        db.commit()
        print(f"Invitation for a {inv.role}" + (f", roll number {inv.roll_no}" if inv.roll_no else "")
              + (f", only for {inv.email}" if inv.email else "") + f", valid until {inv.expires_at:%Y-%m-%d %H:%M} UTC.")
        print(f"Code (shown once): {code}")
    return 0


def check_answers(args) -> int:
    """List the extracted sheets on which an approved question was never read. Reads only, and prints ids and question
    numbers, never a student's name, roll number or answer."""
    from backend.app.db import models as m
    from backend.app.db.session import get_engine, new_session
    from backend.app.services import review_service

    engine = get_engine()
    if "student_responses" not in inspect(engine).get_table_names():
        return _fail(f"{engine.url.render_as_string(hide_password=True)} is not a SNAPTIX database")
    print(f"Database: {engine.url.render_as_string(hide_password=True)}")
    with new_session() as db:
        sheets = db.query(m.Submission).filter(m.Submission.status.not_in(("UPLOADED", "PROCESSING"))).all()
        found = 0
        for sub in sheets:
            missing = review_service.missing_answers(db, sub.id)
            never_read = db.query(m.StudentResponse).filter_by(submission_id=sub.id).count() == 0
            if not missing or (sub.status == "FAILED" and never_read):  # complete, or Retry reads all of it
                continue
            found += 1
            res = db.query(m.AssessmentResult).filter_by(submission_id=sub.id).first()
            print(f"  sheet {sub.id} of assessment {sub.assessment_id}: no answer for {', '.join(missing)}"
                  + (" (published)" if res and res.published else ""))
        print(f"{found} of {len(sheets)} sheets have approved questions that were never read.")
    return 0


def check_marks(args) -> int:
    """List results whose marks do not fit their questions' maximum marks. Reads only, and prints ids, question numbers
    and marks, never a student's name, roll number or answer."""
    from backend.app.db import models as m
    from backend.app.db.session import get_engine, new_session
    from backend.app.services import review_service

    engine = get_engine()
    shown = engine.url.render_as_string(hide_password=True)
    tables = inspect(engine)
    if "human_reviews" not in tables.get_table_names():
        return _fail(f"{shown} is not a SNAPTIX database")
    if "max_marks" not in {c["name"] for c in tables.get_columns("human_reviews")}:
        return _fail(f"{shown} is older than this program: migrate a copy of it and check the copy. Nothing was changed.")
    print(f"Database: {shown}")
    with new_session() as db:
        found = review_service.impossible_results(db)
        for result in found:
            print(f"  sheet {result['submission_id']}{' (published)' if result['published'] else ''}: " + "; ".join(result["problems"]))
        print(f"{len(found)} of {db.query(m.AssessmentResult).count()} results have marks that do not fit their questions.")
    return 0


def check_results(args) -> int:
    """List results from earlier versions that need a person's decision: students with more than one published result in
    an assessment, and final marks from accepting an evaluation that had judged nothing. Reads only, and prints ids and
    question numbers, never a student's name, roll number or answer."""
    from backend.app.db.session import new_session
    from backend.app.services import review_service

    engine = _migrated_engine()
    if engine is None:
        return 1
    print(f"Database: {engine.url.render_as_string(hide_password=True)}")
    with new_session() as db:
        several, unjudged = review_service.students_with_several_published(db), review_service.accepted_unjudged_answers(db)
    for s in several:
        print(f"  assessment {s['assessment_id']}: published sheets of one student: {', '.join(s['submission_ids'])}")
    for u in unjudged:
        print(f"  sheet {u['submission_id']}{' (published)' if u['published'] else ''}: {u['question']} was accepted without AI marks")
    print(f"{len(several)} students have more than one published result in an assessment. Unpublish the ones that do not count.")
    print(f"{len(unjudged)} answers have final marks from accepting an evaluation that judged nothing. Review them again.")
    return 0


def main(argv=None) -> int:
    load_project_env()
    parser = argparse.ArgumentParser(prog="python -m backend.app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("create-admin", help="create an admin account")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--password-stdin", action="store_true", help="read the password from the first line of stdin")
    p.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    p = commands.add_parser("invite", help="create an invitation code as an admin")
    p.add_argument("--by", required=True, help="email of the admin creating it")
    p.add_argument("--role", required=True, choices=["faculty", "student"])
    p.add_argument("--roll-no", help="student invitations: the roll number the account will own")
    p.add_argument("--email", help="only this address may register with it")
    p.add_argument("--hours", type=int, default=72, help="how long it stays valid (default 72)")
    commands.add_parser("check-answers", help="list sheets with approved questions that were never read (read-only)")
    commands.add_parser("check-marks", help="list results whose marks do not fit their questions (read-only)")
    commands.add_parser("check-results", help="list results of earlier versions that need a decision (read-only)")
    args = parser.parse_args(argv)
    return {"create-admin": create_admin, "invite": invite, "check-answers": check_answers,
            "check-marks": check_marks, "check-results": check_results}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())

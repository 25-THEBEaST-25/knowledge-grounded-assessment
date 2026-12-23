"""DEMONSTRATION DATA ONLY, for a separate demo database. Never run it on real data: it refuses any database whose
file or database name does not contain "demo", and, with --owner, any storage folder (STORAGE_DIR) whose name does
not either, so demo files never land beside real uploads.

Writes the sample materials and a SYNTHETIC PRINTED-TEXT answer sheet PNG to --out, for uploading live in the demo.
The sheet is printed text, not handwriting: it demonstrates the pipeline, not handwriting accuracy.
With --owner EMAIL it also creates a clearly-labelled demo assessment (is_demo=True) with those materials, owned by
that existing faculty account, for a demo that starts after setup.

Run from the repo root, with DATABASE_URL naming the demo database (docs/DEMO.md):
    python -m backend.scripts.demo_seed [--out demo_assets] [--owner prof@example.edu]
Safe to re-run: it reuses an existing demo assessment with the same title."""
import argparse
import os
from pathlib import Path

from PIL import Image, ImageDraw

from backend.app.db import models as m
from backend.app.db.session import get_engine, session_scope
from backend.app.services import materials_service as mat

TITLE = "[DEMO] Computer Networks Quiz 1"
DOCS = {
    "question_paper": ("demo_question_paper.txt",
                       "Q1(a) Explain the TCP three-way handshake. [4 marks]\nQ1(b) State the purpose of the sliding window. [2 marks]\n"),
    "model_answer": ("demo_model_answers.txt",
                     "Q1(a) The client sends SYN, the server replies with SYN-ACK and the client answers with ACK, establishing a reliable connection.\n"
                     "Q1(b) The sliding window controls how much data may be in flight before an acknowledgement, giving flow control.\n"),
    "rubric": ("demo_rubric.txt",
               "Q1(a)\n- Client sends SYN (1 mark)\n- Server replies SYN-ACK (2 marks) (partial credit)\n- Client sends ACK (1 mark)\n"
               "Q1(b)\n- Explains flow control (2 marks)\n"),
    "reference": ("demo_reference_notes.txt",
                  "TCP uses sequence numbers and acknowledgements. The window size advertises receiver buffer space.\n"),
}
SHEET = ["Q1(a) The client sends SYN to the server.", "The server replies with SYN-ACK. Then the client sends ACK.",
         "Q1(b) The sliding window limits unacknowledged data", "in flight, which gives flow control."]


def make_sheet(path: Path) -> None:
    img = Image.new("RGB", (1200, 500), "white")
    d = ImageDraw.Draw(img)
    for i, line in enumerate(SHEET):
        d.text((40, 40 + i * 60), line, fill="black")  # default bitmap font; synthetic, printed
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def is_demo_database(url) -> bool:
    """True only for a database whose file or database name says "demo": the guard against seeding real data."""
    name = (url.database or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    return "demo" in name


def is_demo_storage(path: Path) -> bool:
    """True only for a storage folder whose own name says "demo" (e.g. ./demo_storage), never the default ./storage."""
    return "demo" in path.name.lower()


def write_samples(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, text in DOCS.values():
        (out / name).write_text(text, encoding="utf-8")
    make_sheet(out / "demo_answer_sheet.png")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="demo_assets")
    ap.add_argument("--owner", help="email of an existing faculty account to own a ready-made demo assessment")
    args = ap.parse_args(argv)
    out = Path(args.out)
    engine = get_engine()
    if not is_demo_database(engine.url):
        print(f"error: {engine.url.render_as_string(hide_password=True)} is not a demo database (its name must contain "
              "\"demo\"). Set DATABASE_URL to one, e.g. sqlite:///./demo.db; see docs/DEMO.md.")
        return 2
    write_samples(out)
    print(f"Sample materials and a synthetic printed-text answer sheet: {out}/")
    if not args.owner:
        return 0
    folder = Path(os.getenv("STORAGE_DIR", "./storage")).resolve()  # as storage.root() reads it, without creating it
    if not is_demo_storage(folder):
        print(f"error: the storage folder {folder.name}/ is not a demo one (its name must contain \"demo\"). "
              "Set STORAGE_DIR, e.g. ./demo_storage, or use scripts/demo.sh; see docs/DEMO.md.")
        return 2
    with session_scope() as db:
        owner = db.query(m.User).filter_by(email=args.owner.strip().lower(), role="faculty", is_active=True).first()
        if owner is None:
            print(f"error: no active faculty account {args.owner}. Invite and register it first.")
            return 2
        a = db.query(m.Assessment).filter_by(title=TITLE, is_demo=True).first()
        if a is None:
            a = mat.create_assessment(db, subject_code="DEMO-CN", subject_name="Computer Networks (demo)", title=TITLE,
                                      actor=owner.name, is_demo=True)
            for kind, (name, text) in DOCS.items():
                mat.add_document(db, a, kind, name, text.encode(), owner.name)
            db.flush()
        if not db.query(m.AssessmentMember).filter_by(assessment_id=a.id, user_id=owner.id).first():
            db.add(m.AssessmentMember(assessment_id=a.id, user_id=owner.id, role="owner", can_publish=True))
        print(f"Demo assessment {TITLE!r} (status {a.status}), owned by {owner.email}.")
        print("Approve its materials in the app, then upload the sheet above.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

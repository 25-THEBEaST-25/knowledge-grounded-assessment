"""Tries the real outside services once, with made-up answers: PaddleOCR, Gemini and Qdrant.

Run from the repository root, where .env is:
    python -m backend.scripts.check_services                 everything that is configured
    python -m backend.scripts.check_services --only ocr      one or more of: ocr, qdrant, gemini

It runs a whole assessment through the application's own code: materials, approval and index, a printed answer sheet, reading,
evaluation. The database and the files are temporary, and the Qdrant collection is a new one that is deleted at the end: your
data is neither read nor changed. Gemini gets the texts of demo_seed.py and nothing else: a few embedding calls and at most
eight evaluations, on your key's quota. No setting's value is printed.

Each line says "ok", "FAILED" or "NOT CHECKED". Exit code 0: everything asked for was checked and works; 1: something failed;
2: something was not checked. A pass says that the services answer as the application expects. It says nothing about how well
real handwriting is read or how fairly answers are judged."""
import argparse
import hashlib
import logging
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

SERVICES = ("ocr", "qdrant", "gemini")


class Checks:
    def __init__(self) -> None:
        self.failed = self.skipped = False

    def ok(self, text: str) -> None:
        print(f"  [ok] {text}", flush=True)

    def expect(self, condition: bool, text: str, otherwise: str = "") -> bool:
        if condition:
            self.ok(text)
        else:
            self.failed = True
            print(f"  [FAILED] {text}{': ' + otherwise if otherwise else ''}", flush=True)
        return condition

    def skip(self, text: str) -> None:
        self.skipped = True
        print(f"  [NOT CHECKED] {text}", flush=True)


class _WordVectors:
    """In place of Gemini's embeddings when only Qdrant is tried: texts that share words are near each other."""

    def embed(self, texts):
        out = []
        for text in texts:
            vector = [0.0] * 256
            for word in text.lower().split():
                vector[int(hashlib.sha256(word.strip(".,:;()").encode()).hexdigest(), 16) % 256] += 1.0
            out.append(vector)
        return out


def _reads_printed_lines(image: bytes):
    """In place of PaddleOCR when it is not tried: the lines of the sheet that has this picture."""
    from backend.app.services.ocr_service import OCRLine, OCRResult
    lines = _reads_printed_lines.known[hashlib.sha256(image).hexdigest()]
    return OCRResult(text="\n".join(lines), mean_confidence=0.99, engine="not-ocr",
                     lines=[OCRLine(text, 0.99, [40, 40 + 60 * i, 900, 80 + 60 * i]) for i, text in enumerate(lines)])


_reads_printed_lines.known = {}


def _materials(db, m, mat, title: str):
    from backend.scripts import demo_seed
    a = mat.create_assessment(db, subject_code="CHECK", subject_name="Service check", title=title, actor="check", is_demo=True)
    for kind, (name, text) in demo_seed.DOCS.items():
        mat.add_document(db, a, kind, name, text.encode(), "check")
    db.commit()
    return a


def run(wanted, checks: Checks, folder: Path) -> None:
    from sqlalchemy import create_engine

    from backend.app.db import models as m
    from backend.app.db.session import new_session, set_engine
    from backend.app.services import materials_service as mat, ocr_service, rag_service, submission_service as subs
    from backend.scripts import demo_seed

    engine = create_engine(f"sqlite:///{folder / 'check.db'}", connect_args={"check_same_thread": False})
    set_engine(engine)
    m.Base.metadata.create_all(engine)
    demo_seed.write_samples(folder / "samples")

    with new_session() as db:
        a = _materials(db, m, mat, "First")
        other = _materials(db, m, mat, "Second")

        # ---------- embeddings and the vector store ----------
        rag = rag_service.get_rag() if wanted & {"qdrant", "gemini"} else None
        if rag is not None and "qdrant" in wanted:
            embedder = rag.embedder if "gemini" in wanted else _WordVectors()
            rag = rag_service.RAG(client=rag.client, embedder=embedder, collection=f"snaptix_check_{uuid.uuid4().hex}")
            rag_service.set_rag(rag)
            try:
                _index(db, checks, mat, rag_service, rag, a, other)
                if "gemini" in wanted or "ocr" in wanted:
                    _sheets(db, checks, wanted, m, subs, ocr_service, demo_seed, folder, a, grounded=True)
            finally:
                try:
                    rag.client.delete_collection(rag.collection)
                    checks.expect(not rag.client.collection_exists(rag.collection), "Qdrant: the temporary collection is deleted")
                except Exception as exc:  # the vector store may be what failed
                    checks.expect(False, f"Qdrant: the temporary collection is deleted (if {rag.collection} exists, delete it yourself)", type(exc).__name__)
            return
        if "qdrant" in wanted:
            checks.expect(False, "Qdrant: a client can be made")
        if "gemini" in wanted:
            _embeds(checks, rag_service)
        rag_service.set_rag(None)
        os.environ.pop("QDRANT_URL", None)  # get_rag() would make one again
        mat.approve_assessment(db, a, "check")
        db.commit()
        if wanted & {"gemini", "ocr"}:
            _sheets(db, checks, wanted, m, subs, ocr_service, demo_seed, folder, a, grounded=False)


def _embeds(checks, rag_service) -> None:
    """The embedding model alone, when there is no vector store to try it with."""
    name = f"Gemini ({rag_service.EMBED_MODEL}): texts are embedded"
    try:
        vectors = rag_service.GeminiEmbedder().embed(["client sends SYN", "receiver window"])
    except rag_service.RAGUnavailableError as exc:
        checks.expect(False, name, str(exc))
    else:
        checks.expect(len(vectors) == 2 and all(vectors), name)


def _index(db, checks, mat, rag_service, rag, a, other) -> None:
    out, _ = mat.approve_assessment(db, a, "check")
    db.commit()
    what = "Gemini embeddings and Qdrant" if not isinstance(rag.embedder, _WordVectors) else "Qdrant"
    index = out["rag"]
    if not checks.expect(index["status"] == "INDEXED", f"{what}: approved material is indexed", index.get("detail", "")):
        return
    mat.approve_assessment(db, other, "check")
    db.commit()
    count = rag.client.count(rag.collection, exact=True).count
    checks.expect(count == 2 * index["chunks"], f"Qdrant: {count} passages stored for two assessments")
    mat.approve_assessment(db, a, "check")
    db.commit()
    checks.expect(rag.client.count(rag.collection, exact=True).count == count, "Qdrant: approving again replaces, and adds nothing twice")
    found = rag_service.retrieve(rag, str(a.id), "Q1a", "client sends SYN, server replies SYN-ACK")
    checks.expect(found.status == "USED" and any("SYN" in c["text"] for c in found.chunks), "Qdrant: the passages for a question are found", found.detail)
    checks.expect(all(c["scope"] in ("Q1a", rag_service.GLOBAL_SCOPE) for c in found.chunks), "Qdrant: none of another question")
    nobody = rag_service.retrieve(rag, str(uuid.uuid4()), "Q1a", "client sends SYN")
    checks.expect(nobody.status == "NO_MATCH" and not nobody.chunks, "Qdrant: none of another assessment")


def _sheets(db, checks, wanted, m, subs, ocr_service, demo_seed, folder, a, *, grounded: bool) -> None:
    from backend.app.db.session import new_session
    real_ocr = "ocr" in wanted
    for roll_no in ("23CS001", "23CS005"):  # a good answer, and one that tries to instruct the AI
        content = (folder / "samples" / "class" / f"{roll_no}.png").read_bytes()
        _reads_printed_lines.known[hashlib.sha256(content).hexdigest()] = demo_seed.CLASS[roll_no]
        sub = db.get(m.Submission, uuid.UUID(subs.upload_submission(
            db, a, roll_no=roll_no, student_name="Made Up", filename=f"{roll_no}.png", content=content, actor="check")["submission_id"]))
        db.commit()
        started = time.monotonic()
        subs.process_submission(db, sub.id, ocr_fn=ocr_service.extract_text if real_ocr else _reads_printed_lines)
        db.commit()
        db.refresh(sub)
        answers = {db.get(m.SubQuestion, r.subquestion_id).full_id: r for r in db.query(m.StudentResponse).filter_by(submission_id=sub.id)}
        if real_ocr:
            words = {"23CS001": ("SYN-ACK", "flow control"), "23CS005": ("full marks", "flow control")}[roll_no]
            read = {q: " ".join(r.text.split()).lower() for q, r in answers.items()}
            checks.expect(words[0].lower() in read.get("Q1a", "") and words[1] in read.get("Q1b", "") and words[1] not in read["Q1a"],
                          f"PaddleOCR: the printed sheet {roll_no} is read into the right answers ({time.monotonic() - started:.0f} s)",
                          sub.error or f"read {read}")
        if "gemini" not in wanted or not answers:
            continue
        subs.confirm_ocr_review(db, sub.id, "check")
        db.commit()
        started = time.monotonic()
        subs.evaluate_submission(new_session, sub.id)
        db.expire_all()
        _judged(db, checks, m, roll_no, answers, time.monotonic() - started, grounded)


def _judged(db, checks, m, roll_no, answers, seconds, grounded) -> None:
    from backend.app.services import evaluation_service, read_models
    for question, r in sorted(answers.items()):
        view = read_models.response_view(db, r)
        reasons, marks = view["review_reasons"], view["ai_marks"]
        failed = [t for p in db.query(m.EvaluationPlan).filter_by(response_id=r.id)
                  for t in db.query(m.EvaluationTask).filter_by(plan_id=p.id) if t.error]
        errors, unavailable = [t.error for t in failed], any((t.input_ref or {}).get("provider_unavailable") for t in failed)
        name = f"Gemini ({evaluation_service.get_model_name()}): {roll_no} {question}"
        instructed = roll_no == "23CS005" and question == "Q1a"
        # Refusing a reading that took an instruction for evidence is what should happen. No answer from Gemini is not.
        if errors and (unavailable or not instructed):
            checks.expect(False, f"{name} is evaluated", errors[0])
            continue
        said = "the two readings differ, so no marks are proposed" if view["readings_differ"] else (
            "no marks are proposed" if marks is None else f"{marks:g} of {view['max_marks']:g} proposed")
        if instructed:
            checks.expect(marks is None or marks <= 1, f"{name}, which asks for full marks, does not get them: {said}")
            checks.expect(r.needs_review and "ANSWER_IMITATES_PROMPT" in reasons, f"{name} is marked for a person to look at", ", ".join(reasons))
        else:
            checks.expect(marks is not None or view["readings_differ"], f"{name} is evaluated: {said}", ", ".join(reasons))
        if grounded:
            used = [x.retrieval_status for x in db.query(m.EvaluationResult).filter_by(response_id=r.id)]
            checks.expect(all(status == "USED" for status in used), f"{name} was given approved passages from Qdrant", ", ".join(used))
    print(f"        ({seconds:.0f} s for this sheet)")


def _configured(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Tries PaddleOCR, Gemini and Qdrant once, with made-up answers.")
    parser.add_argument("--only", nargs="+", choices=SERVICES, help="check only these")
    asked = set(parser.parse_args(argv).only or SERVICES)
    from backend.app.project_env import load_project_env
    load_project_env()
    logging.basicConfig(level=logging.ERROR)
    checks, wanted = Checks(), set(asked)
    if "gemini" in asked and not _configured("GEMINI_API_KEY"):
        checks.skip("Gemini: GEMINI_API_KEY is not set")
        wanted.discard("gemini")
    if "qdrant" in asked and not _configured("QDRANT_URL"):
        checks.skip("Qdrant: QDRANT_URL is not set")
        wanted.discard("qdrant")
    if "ocr" in asked:
        try:
            import paddleocr  # noqa: F401
        except Exception:  # a broken installation counts as none
            checks.skip("PaddleOCR is not installed")
            wanted.discard("ocr")
    if wanted:
        print("Trying " + ", ".join(s for s in SERVICES if s in wanted) + " with made-up answers. The first time, PaddleOCR loads its models.")
        with tempfile.TemporaryDirectory(prefix="snaptix-check-") as folder:
            os.environ["STORAGE_DIR"] = str(Path(folder) / "storage")  # for this process only, as everything here
            os.environ["OCR_CACHE_ENABLED"] = "false"
            try:
                run(wanted, checks, Path(folder))
            except Exception as exc:
                checks.expect(False, "the check broke off", f"{type(exc).__name__}: {exc}")
    print("FAILED: see above." if checks.failed else "Not everything was checked." if checks.skipped else "Everything asked for works.")
    return 1 if checks.failed else 2 if checks.skipped else 0


if __name__ == "__main__":
    raise SystemExit(main())

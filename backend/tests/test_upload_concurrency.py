"""Uploads at the same time (api/assessments.py, _upload_lock): one assessment never waits for another, a student's
sheet never waits for a material upload, and uploads to one assessment still cannot trip over each other.

Uses the world of test_assessment_access: Alice owns X, Bob owns Y, Sam is the student of X. On SQLite, and on
PostgreSQL when configured; the cases with a row lock need PostgreSQL. Made-up people only."""
import gc
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from backend.app.api import assessments as api
from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import audit, materials_service, rag_service, storage
from backend.app.services import submission_service as subs
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.assessment_helpers import MODEL_ANSWERS, HashEmbedder, png
from backend.tests.test_assessment_access import build_assessment, world  # noqa: F401
from backend.tests.test_content_lock import NEW_PAPER, aid, locked, show_questions, stored, upload, without_sheets
from backend.tests.test_student_portal import access

WAITS = 1  # seconds after which a request counts as waiting
SOON = 15  # a request that waits for nothing ends well within this


class Gate:
    """Stops the code that calls it until open(): whoever is inside keeps the locks it has."""

    def __init__(self):
        self.reached, self._open = threading.Event(), threading.Event()

    def __call__(self):
        self.reached.set()
        assert self._open.wait(60), "the test never opened the gate"

    def open(self):
        self._open.set()


@pytest.fixture()
def gate():
    g = Gate()
    yield g
    g.open()  # also after a failure, or the pool would never end


@pytest.fixture()
def pool(gate):
    with ThreadPoolExecutor(12) as p:
        yield p
        gate.open()


@pytest.fixture()
def slow_file(gate, monkeypatch):
    """Reading a file called slow.txt stops at the gate, as a long scan would."""
    real = materials_service.extract_material_text

    def read(filename, *args, **kw):
        if filename == "slow.txt":
            gate()
        return real(filename, *args, **kw)
    monkeypatch.setattr(materials_service, "extract_material_text", read)


@pytest.fixture()
def slow_indexing(gate, monkeypatch, db_engine):
    """An approval stops at the gate while it talks to the embedding service: it has the assessment row by then."""
    if db_engine.dialect.name != "postgresql":
        pytest.skip("needs row locks")

    class Slow(HashEmbedder):
        def embed(self, texts):
            gate()
            return super().embed(texts)
    monkeypatch.setattr(rag_service.get_rag(), "embedder", Slow())


def sheet(who, assessment_id, roll="R100", seed=50, name="sheet.png"):
    return who.post(f"/assessments/{assessment_id}/submissions", data={"roll_no": roll, "student_name": "New"},
                    files={"file": (name, png(seed))})


def own_sheet(w, assessment_id, seed=60):
    return w["sam"].post(f"/students/me/assessments/{assessment_id}/submissions", files={"file": ("s.png", png(seed))})


def paper(who, assessment_id, text=b"Q1(a) What is UDP? [4 marks]\n", name="paper.txt", kind="question_paper"):
    return who.post(f"/assessments/{assessment_id}/documents", data={"kind": kind}, files={"file": (name, text)})


def waiting(future) -> bool:
    try:
        future.result(timeout=WAITS)
    except TimeoutError:
        return True
    return False


def files_stored() -> set:
    return {str(p.relative_to(storage.root())) for p in storage.root().rglob("*") if p.is_file()}


def paths_recorded() -> set:
    with new_session() as db:
        return {p for (p,) in db.query(m.Document.storage_path)} | {p for (p,) in db.query(m.Submission.storage_path)}


# ---------- 1. unrelated uploads do not wait ----------
def test_a_slow_upload_to_one_assessment_does_not_delay_another(world, gate, pool, slow_file):
    w = world
    slow = pool.submit(upload, w, "notes", b"slow notes", "alice", "slow.txt")
    assert gate.reached.wait(SOON)
    y = w["Y"]["id"]
    assert pool.submit(paper, w["bob"], y, b"about TCP", "n.txt", "notes").result(SOON).status_code == 201
    assert w["bob"].post(f"/assessments/{y}/approve").status_code == 200
    assert pool.submit(sheet, w["bob"], y).result(SOON).status_code == 201
    assert not slow.done()
    gate.open()
    assert slow.result(SOON).status_code == 201


def test_an_approval_in_progress_delays_no_other_assessment(world, gate, pool, slow_indexing):
    """The defect: a material upload to X waited for the row an approval of X had, and every other upload waited for
    that upload. A student who submitted elsewhere before the deadline was refused as late."""
    w = world
    z = build_assessment_without_indexing(w["bob"], "Quiz Z", gate)
    w["bob"].post(f"/assessments/{z}/students", json={"students": [{"roll_no": "R001"}]})
    assert upload(w, "notes", b"first notes").status_code == 201  # X is in DRAFT: approving it changes its row
    approval = pool.submit(w["alice"].post, f"/assessments/{aid(w)}/approve")
    assert gate.reached.wait(SOON)
    queued = pool.submit(upload, w, "notes", b"more notes", "alice", "more.txt")
    assert waiting(queued)  # the same assessment: it has to
    deadline = datetime.now(timezone.utc) + timedelta(seconds=SOON)
    assert access(w["bob"], z, student_uploads_open=True, uploads_close_at=deadline.isoformat()).status_code == 200
    assert pool.submit(own_sheet, w, z).result(SOON).status_code == 201
    assert pool.submit(sheet, w["bob"], w["Y"]["id"]).result(SOON).status_code == 201
    assert pool.submit(paper, w["bob"], w["Y"]["id"]).result(SOON).status_code == 201
    assert not approval.done() and not queued.done()
    gate.open()
    assert approval.result(SOON).status_code == 200 and queued.result(SOON).status_code == 201


def build_assessment_without_indexing(who, title, gate) -> str:
    """The approval inside build_assessment must not stop at the gate."""
    rag, slow = rag_service.get_rag(), rag_service.get_rag().embedder
    rag.embedder = HashEmbedder()
    try:
        return build_assessment(who, title, "R050", seed=5)["id"]
    finally:
        rag.embedder = slow


def test_a_sheet_does_not_wait_for_a_material_upload_to_the_same_assessment(world, gate, pool, slow_file):
    """Students near the deadline must not wait while faculty add notes."""
    w = world
    slow = pool.submit(upload, w, "notes", b"slow notes", "alice", "slow.txt")
    assert gate.reached.wait(SOON)
    assert pool.submit(sheet, w["alice"], aid(w)).result(SOON).status_code == 201
    assert not slow.done()
    gate.open()
    assert slow.result(SOON).status_code == 201


def test_scanned_material_is_still_read_one_file_at_a_time(world, gate, pool, monkeypatch):
    """PaddleOCR's predict has no lock of its own; the process-wide upload lock used to keep material scans apart."""
    w, running, most, guard = world, [], [], threading.Lock()

    def ocr(_page):
        with guard:
            running.append(1)
            most.append(len(running))
        gate.reached.set()
        threading.Event().wait(0.3)
        with guard:
            running.pop()
        return type("R", (), {"text": "Q1(a) What is TCP? [4 marks]"})()

    def no_text(*_):
        raise materials_service.UnsupportedDocumentError("no text layer")
    monkeypatch.setattr(materials_service, "extract_text_from_document", no_text)
    monkeypatch.setattr("backend.app.services.ocr_service.extract_text", ocr)
    monkeypatch.setattr("backend.app.services.pdf_utils.render_pdf_pages", lambda _c: [b"page"])
    a, b = (pool.submit(paper, w[who], w[x]["id"], f"%PDF {x}".encode(), "scan.pdf", "notes")
            for who, x in (("alice", "X"), ("bob", "Y")))
    assert a.result(SOON).status_code == 201 and b.result(SOON).status_code == 201
    assert len(most) == 2 and max(most) == 1


# ---------- 2. uploads that touch the same things stay safe ----------
def test_the_same_document_sent_many_times_at_once_is_stored_once(world, pool):
    w = world
    answers = [f.result(SOON) for f in [pool.submit(upload, w, "notes", b"the same notes", "alice", "same.txt")
                                        for _ in range(6)]]
    assert [r.status_code for r in answers] == [201] * 6
    assert sorted(r.json()["duplicate"] for r in answers) == [False] + [True] * 5
    assert len({r.json()["document_id"] for r in answers}) == 1


def test_different_papers_sent_at_once_get_their_own_versions_and_the_last_one_counts(world, pool):
    w = without_sheets(world)  # these papers change the maximum marks, which a marked question refuses (max-marks PR)
    texts = [f"Q1(a) Wording {i}? [{i + 1} marks]\n".encode() for i in range(5)]
    for f in [pool.submit(upload, w, "question_paper", t, "alice", f"p{i}.txt") for i, t in enumerate(texts)]:
        assert f.result(SOON).status_code == 201
    with new_session() as db:
        docs = db.query(m.Document).filter_by(assessment_id=uuid.UUID(aid(w)), kind="question_paper").all()
        assert sorted(d.version for d in docs) == [1, 2, 3, 4, 5, 6]  # the first is the one the world was built with
        last = max(docs, key=lambda d: d.version).filename
        q1a = db.query(m.SubQuestion).join(m.Question).filter(
            m.Question.assessment_id == uuid.UUID(aid(w)), m.SubQuestion.full_id == "Q1a").one()
        i = int(last[1])
        assert q1a.text.startswith(f"Wording {i}?") and q1a.max_marks == i + 1  # text and marks of one paper


def test_the_same_sheet_sent_many_times_at_once_is_stored_once(world, pool):
    w = world
    answers = [f.result(SOON) for f in [pool.submit(sheet, w["alice"], aid(w)) for _ in range(6)]]
    assert [r.status_code for r in answers] == [201] * 6
    assert len({r.json()["submission_id"] for r in answers}) == 1
    assert sorted(r.json()["duplicate"] for r in answers) == [False] + [True] * 5


def test_a_student_sending_different_sheets_at_once_submits_one(world, pool):
    w = world
    y = w["Y"]["id"]
    w["bob"].post(f"/assessments/{y}/students", json={"students": [{"roll_no": "R001"}]})
    assert access(w["bob"], y, student_uploads_open=True).status_code == 200
    codes = [f.result(SOON).status_code for f in [pool.submit(own_sheet, w, y, 60 + i) for i in range(5)]]
    assert sorted(codes) == [201] + [409] * 4
    with new_session() as db:
        sam = db.query(m.Student).filter_by(roll_key="r001").one().id
        assert db.query(m.Submission).filter_by(assessment_id=uuid.UUID(y), student_id=sam).count() == 1


def test_a_new_student_in_two_assessments_at_once_is_one_student(world, pool, monkeypatch):
    """The process-wide lock used to keep these apart. Both look the roll number up before either has added it."""
    w, both = world, threading.Barrier(2, timeout=SOON)
    real = m.roll_key

    def together(value):
        key = real(value)
        if threading.current_thread() is not threading.main_thread() and value.strip().lower() == "n900":
            try:
                both.wait()
            except threading.BrokenBarrierError:
                pass
        return key
    monkeypatch.setattr(subs.m, "roll_key", together)
    x, y = pool.submit(sheet, w["alice"], aid(w), "N900"), pool.submit(sheet, w["bob"], w["Y"]["id"], "n900")
    assert (x.result(30).status_code, y.result(30).status_code) == (201, 201)
    with new_session() as db:
        student = db.query(m.Student).filter_by(roll_key="n900").one()
        assert student.roll_no in ("N900", "n900")
        assert db.query(m.Submission).filter_by(student_id=student.id).count() == 2


# ---------- 3. approval and uploads at the same time ----------
def consistent(w) -> None:
    """The assessment is approved exactly if everything in it is."""
    with new_session() as db:
        a = db.get(m.Assessment, uuid.UUID(aid(w)))
        parts = [sq.approved and sq.model_answer.approved for q in db.query(m.Question).filter_by(assessment_id=a.id)
                 for sq in q.subquestions] + [d.approved for d in db.query(m.Document).filter_by(assessment_id=a.id)]
        assert (a.status == "MATERIALS_APPROVED") == all(parts), (a.status, parts)
    assert files_stored() == paths_recorded()


def test_material_read_while_an_approval_commits_still_needs_approval(world, gate, pool, slow_file):
    w = world
    assert upload(w, "notes", b"first notes").status_code == 201  # DRAFT when the slow upload starts
    slow = pool.submit(upload, w, "model_answer", MODEL_ANSWERS + b"(second version)\n", "alice", "slow.txt")
    assert gate.reached.wait(SOON)
    assert w["alice"].post(f"/assessments/{aid(w)}/approve").status_code == 200
    gate.open()
    assert slow.result(SOON).status_code == 201
    assert w["alice"].get(f"/assessments/{aid(w)}").json()["status"] == "DRAFT"
    consistent(w)


def test_an_approval_that_waited_for_an_upload_approves_what_it_stored(world, pool, db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("needs row locks")
    w = world
    with new_session() as db:
        a = db.get(m.Assessment, uuid.UUID(aid(w)))
        materials_service.add_document(db, a, "model_answer", "v2.txt", MODEL_ANSWERS + b"(second version)\n", "Alice")
        db.flush()
        approval = pool.submit(w["alice"].post, f"/assessments/{aid(w)}/approve")
        assert waiting(approval)
        db.commit()
    assert approval.result(SOON).status_code == 200
    assert w["alice"].get(f"/assessments/{aid(w)}").json()["status"] == "MATERIALS_APPROVED"
    consistent(w)


def test_approvals_and_uploads_in_any_order_leave_consistent_records(world, pool, db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("needs row locks")
    w = world
    for turn in range(4):
        jobs = [pool.submit(w["alice"].post, f"/assessments/{aid(w)}/approve") for _ in range(2)]
        jobs += [pool.submit(upload, w, "model_answer", MODEL_ANSWERS + f"(turn {turn}, {i})\n".encode(), "alice",
                             f"m{turn}{i}.txt") for i in range(2)]
        jobs += [pool.submit(sheet, w["bob"], w["Y"]["id"], f"T{turn}", 70 + turn)]
        assert {f.result(30).status_code for f in jobs} <= {200, 201}
        consistent(w)


# ---------- 4. a failed upload leaves nothing ----------
def test_a_refused_upload_leaves_no_file_and_no_record(world):
    w = world
    show_questions(w)
    before, files = stored(w), files_stored()
    for kind, content in (("model_answer", MODEL_ANSWERS + b"Q9 An answer to a question that is not there.\n"),
                          ("rubric", b"Q9\n- A criterion for a question that is not there (2 marks)\n"),
                          ("question_paper", NEW_PAPER)):
        locked(upload(w, kind, content))
        assert stored(w) == before and files_stored() == files == paths_recorded()


def failing(*_args, **_kw):
    raise OSError("no space left on device")


@pytest.mark.parametrize("broken", ["the disk", "the database"])
@pytest.mark.parametrize("what", ["material", "sheet"])
def test_an_upload_that_breaks_leaves_nothing_and_can_be_repeated(world, monkeypatch, broken, what):
    w = world

    def send():
        return upload(w, "notes", b"new notes") if what == "material" else sheet(w["alice"], aid(w))
    before, files = stored(w), files_stored()
    with new_session() as db:
        students = db.query(m.Student).count()
    with monkeypatch.context() as broke:
        if broken == "the disk":
            broke.setattr(storage.os, "replace", failing)
        else:
            broke.setattr(audit, "log", failing)
        with pytest.raises(OSError):  # the test client re-raises what the API answers with 500
            send()
    assert stored(w) == before and files_stored() == files
    with new_session() as db:
        assert db.query(m.Student).count() == students
    assert send().status_code == 201  # neither the lock nor a half-made record is left behind
    assert files_stored() == paths_recorded()


# ---------- 5. the lock itself ----------
def test_upload_locks_are_per_assessment_and_do_not_pile_up():
    x, y = str(uuid.uuid4()), str(uuid.uuid4())

    def free(kind, assessment_id) -> bool:
        """Whether another request could upload now."""
        got = threading.Event()

        def take():
            with api._upload_lock(kind, assessment_id):
                got.set()
        t = threading.Thread(target=take)
        t.start()
        ok = got.wait(0.3)
        threads.append(t)
        return ok
    threads = []
    with api._upload_lock("material", x):
        assert not free("material", x)
        assert not free("material", x.upper())  # another spelling of the same id
        assert free("sheet", x) and free("material", y)
    for t in threads:
        t.join(5)
    with pytest.raises(RuntimeError), api._upload_lock("material", x):
        raise RuntimeError
    assert free("material", x)
    for t in threads:
        t.join(5)
    gc.collect()
    assert not [k for k in api._upload_locks if str(k[1]) in (x, y)]

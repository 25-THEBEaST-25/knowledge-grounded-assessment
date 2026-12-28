"""Faculty approve at the same time: no approval fails, changes, or needlessly waits for another assessment's, approving again
adds nothing, and an approval that is not saved leaves nothing behind. On SQLite, and on PostgreSQL when configured."""
import threading
import uuid
from collections import Counter
from types import SimpleNamespace

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import rag_service
from backend.app.services.knowledge_repository import get_knowledge_repository, reset_knowledge_repository
from backend.tests.account_helpers import client, db_engine, fast_hashing, make_user  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import MODEL_ANSWERS, QUESTION_PAPER, REFERENCE, RUBRIC, HashEmbedder
from backend.tests.test_assessment_access import Account
from backend.tests.test_upload_concurrency import SOON, gate, pool, slow_indexing, waiting  # noqa: F401 (fixtures)

PEOPLE = 6


class Store:
    """As much of a Qdrant server as an approval uses. Two requests can both ask for the collection before one makes it."""

    def __init__(self, asked_together=1):
        self.points, self.collections, self.lock = {}, set(), threading.Lock()
        self.asked = threading.Barrier(asked_together)

    def collection_exists(self, name):
        with self.lock:
            exists = name in self.collections
        if not exists:
            try:
                self.asked.wait(5)
            except threading.BrokenBarrierError:
                pass  # the others were quicker
        return exists

    def create_collection(self, name, **_):
        with self.lock:
            if name in self.collections:
                raise ValueError(f"Collection `{name}` already exists!")
            self.collections.add(name)

    def delete(self, _collection, points_selector):
        gone, kept = points_selector.filter.must[0].match.value, points_selector.filter.must_not[0].has_id
        with self.lock:
            self.points = {k: p for k, p in self.points.items() if p["assessment_id"] != gone or k in kept}

    def get_collection(self, _name):
        vectors = SimpleNamespace(size=HashEmbedder.DIM)
        return SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(vectors=vectors)))

    def upsert(self, _collection, points):
        with self.lock:
            self.points.update({p.id: p.payload for p in points})


@pytest.fixture()
def store(db_engine):
    s = Store(PEOPLE if db_engine.dialect.name == "postgresql" else 1)  # SQLite lets one approval in at a time
    rag_service.set_rag(rag_service.RAG(client=s, embedder=HashEmbedder(), collection="t"))
    reset_knowledge_repository()
    yield s
    rag_service.set_rag(None)
    reset_knowledge_repository()


@pytest.fixture()
def drafts(client, store):
    """One assessment for each of six faculty members, with everything uploaded. Each has words of its own."""
    out = []
    for n in range(PEOPLE):
        make_user(email=f"f{n}@example.test", name=f"Faculty {n}")
        who = Account(f"f{n}@example.test")
        aid = who.post("/assessments", json={"subject_code": f"S{n}", "subject_name": "Networks", "title": f"Quiz {n}"}).json()["id"]
        for kind, data in (("question_paper", QUESTION_PAPER), ("rubric", RUBRIC), ("reference", REFERENCE + b"notes%d" % n),
                           ("model_answer", MODEL_ANSWERS.replace(b"establishing", b"word%d establishing" % n))):
            assert who.post(f"/assessments/{aid}/documents", data={"kind": kind}, files={"file": (f"{kind}.txt", data)}).status_code == 201
        out.append((who, aid))
    return out


def approve(draft):
    who, aid = draft
    return who.post(f"/assessments/{aid}/approve")


def together(pool, calls):
    start = threading.Barrier(len(calls))

    def go(call):
        start.wait(SOON)
        return call()
    return [f.result(60) for f in [pool.submit(go, c) for c in calls]]


def shared(aid):
    """What the one-sheet tool would find of this assessment: how often each text is there."""
    return Counter((k.metadata.question_id, k.metadata.document_type, k.content)
                   for k in get_knowledge_repository().retrieve_by_assessment(aid))


def record(aid):
    with new_session() as db:
        a = db.get(m.Assessment, uuid.UUID(aid))
        sqs = db.query(m.SubQuestion).join(m.Question).filter(m.Question.assessment_id == a.id).all()
        return {"status": a.status, "approved": sum(s.approved and s.model_answer.approved for s in sqs), "of": len(sqs),
                "answers": sorted(s.model_answer.text for s in sqs),
                "logged": db.query(m.AuditLog).filter_by(action="assessment.approved", entity_id=aid).count()}


def test_faculty_approve_different_assessments_at_once(drafts, pool, store):
    before = [record(aid) for _, aid in drafts]
    replies = together(pool, [lambda d=d: approve(d) for d in drafts])
    assert [r.status_code for r in replies] == [200] * PEOPLE, [r.text for r in replies]
    assert [r.json()["rag"]["status"] for r in replies] == ["INDEXED"] * PEOPLE  # also those who asked for the collection second
    for n, (_, aid) in enumerate(drafts):
        now = record(aid)
        assert now == {**before[n], "status": "MATERIALS_APPROVED", "approved": 2, "logged": 1}
        mine = shared(aid)
        assert set(mine.values()) == {1} and len(mine) == 7  # two questions, two model answers, two rubrics, the notes
        indexed = [p["text"] for p in store.points.values() if p["assessment_id"] == aid]
        for texts in ([content for _, _, content in mine], indexed):
            assert any(f"word{n} " in t for t in texts)
            assert not any(f"word{other} " in t or f"notes{other}" in t for t in texts for other in range(PEOPLE) if other != n)


def test_approving_again_or_twice_at_once_adds_nothing(drafts, pool, store):
    store.asked.abort()
    who, aid = drafts[0]
    assert approve(drafts[0]).status_code == 200
    once, points = shared(aid), dict(store.points)
    assert {r.status_code for r in together(pool, [lambda: approve(drafts[0])] * 3)} == {200}
    assert shared(aid) == once and store.points == points and record(aid)["status"] == "MATERIALS_APPROVED"


def test_a_changed_model_answer_replaces_the_shared_one(drafts, store):
    store.asked.abort()
    who, aid = drafts[0]
    approve(drafts[0])
    sq = next(i for i in who.get(f"/assessments/{aid}").json()["items"] if i["full_id"].upper().startswith("Q1A"))
    for answer in ("A second answer about SYN.", sq["model_answer"]):  # also back to an earlier text
        assert who.request("PATCH", f"/assessments/{aid}/subquestions/{sq['id']}", json={"model_answer": answer}).status_code == 200
        assert approve(drafts[0]).status_code == 200
        latest = get_knowledge_repository()
        found = [k for k in latest.version_history(aid, "Q1A") if k.metadata.document_type == "model_answer"]
        assert max(found, key=lambda k: k.metadata.version).content == answer


def test_an_approval_that_is_not_saved_shares_nothing(drafts, store, db_engine, monkeypatch):
    store.asked.abort()
    index, approving = rag_service.index_assessment, []
    monkeypatch.setattr(rag_service, "index_assessment", lambda *a: approving.append(1) or index(*a))
    _, aid = drafts[0]
    before = record(aid)

    def broken(conn):
        if approving:  # not the commits before it, such as the session's
            conn.connection.rollback()  # as the database does when the connection is lost
            raise OSError("connection lost")
    event.listen(db_engine, "commit", broken)
    try:
        with pytest.raises(OSError):
            approve(drafts[0])
    finally:
        event.remove(db_engine, "commit", broken)
    assert record(aid) == before and shared(aid) == Counter()
    assert approve(drafts[0]).status_code == 200 and set(shared(aid).values()) == {1}  # it can be repeated


def test_an_approval_in_progress_delays_no_other_approval(drafts, pool, store, slow_indexing, gate, monkeypatch):
    store.asked.abort()
    first = pool.submit(approve, drafts[0])
    assert gate.reached.wait(SOON)
    same = pool.submit(approve, drafts[0])
    assert waiting(same)  # one after the other for the same assessment
    monkeypatch.setattr(rag_service, "index_assessment", rag_service.index_assessment.without_gate)
    assert pool.submit(approve, drafts[1]).result(SOON).status_code == 200
    assert not first.done() and not same.done()
    gate.open()
    assert first.result(SOON).status_code == same.result(SOON).status_code == 200


def test_when_the_database_stays_busy_the_reply_says_so(drafts, store, db_engine):
    """Another process holds what the approval needs, for longer than the database waits."""
    store.asked.abort()
    _, aid = drafts[0]
    before = record(aid)

    @event.listens_for(db_engine, "connect")
    def short(conn, _):
        conn.execute("PRAGMA busy_timeout=200" if db_engine.dialect.name == "sqlite" else "SET lock_timeout='200ms'")
        conn.commit()
    db_engine.dispose()
    with db_engine.connect() as other:
        other.execute(text("UPDATE assessments SET title=title"))
        r = approve(drafts[0])
        other.rollback()
    assert r.status_code == 503 and "Nothing was approved" in r.json()["detail"]
    assert "SQL" not in r.text and "assessments" not in r.text
    assert record(aid) == before and shared(aid) == Counter()
    assert approve(drafts[0]).status_code == 200


@pytest.mark.parametrize("sqlstate, status", [("40P01", 503), ("40001", 503), ("08006", 500)])
def test_only_a_busy_database_is_called_busy(drafts, store, monkeypatch, sqlstate, status):
    """A deadlock can be tried again; a lost connection is another matter and stays an error."""
    class Failure(Exception):
        pass
    Failure.sqlstate = sqlstate

    def fail(*_args, **_kw):
        raise OperationalError("SELECT secret", {}, Failure("detail"))
    monkeypatch.setattr(rag_service, "index_assessment", fail)
    who, aid = drafts[0]
    before = record(aid)
    if status == 500:  # the test client re-raises what the API answers with 500
        with pytest.raises(OperationalError):
            approve(drafts[0])
    else:
        r = approve(drafts[0])
        assert r.status_code == 503 and r.headers["retry-after"] and "secret" not in r.text
    assert record(aid) == before and shared(aid) == Counter()

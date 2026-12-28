"""The older one-sheet tool evaluates answers in parallel threads that share one in-memory store of material."""
import sys
import threading

import pytest

from backend.app.services.knowledge_repository import InMemoryKnowledgeRepository
from backend.app.services.retrieval_service import register_approved_question_material


@pytest.fixture()
def eager_threads():
    before = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)  # a thread is interrupted almost anywhere, as on a busy server
    yield
    sys.setswitchinterval(before)


def test_threads_can_read_and_add_material_at_the_same_time(eager_threads):
    repo, errors = InMemoryKnowledgeRepository(), []
    start = threading.Barrier(6)

    def work(n):
        try:
            start.wait()
            for i in range(60):
                register_approved_question_material("A", f"Q{i % 3}", f"model {n} {i}", {"max_score": 5}, "text", repository=repo)
                repo.retrieve_by_question("A", f"Q{i % 3}")
                repo.retrieve_semantically("model words", assessment_id="A")
        except Exception as exc:
            errors.append(repr(exc))

    threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

    for q in range(3):
        for kind in {ko.metadata.document_type for ko in repo.version_history("A", f"Q{q}")}:
            versions = [ko.metadata.version for ko in repo.version_history("A", f"Q{q}") if ko.metadata.document_type == kind]
            assert sorted(versions) == list(range(1, len(versions) + 1)), kind  # no two are "version 3"

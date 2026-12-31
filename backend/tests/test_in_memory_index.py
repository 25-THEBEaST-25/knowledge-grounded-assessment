"""QDRANT_URL=:memory: is one index for the life of the process, as backend/README.md says: what an approval stored is there for the
evaluation, which is another request."""
import pytest

from backend.app.db import models as m
from backend.app.services import rag_service
from backend.tests.assessment_helpers import HashEmbedder


@pytest.fixture
def in_memory(monkeypatch):
    monkeypatch.setenv("QDRANT_URL", ":memory:")
    monkeypatch.setattr(rag_service, "GeminiEmbedder", HashEmbedder)
    monkeypatch.setattr(rag_service, "_rag_override", None)
    rag_service.in_memory_client.cache_clear()
    yield
    rag_service.in_memory_client.cache_clear()


def test_what_one_request_indexes_the_next_one_finds(in_memory, monkeypatch):
    chunk = rag_service.ChunkRecord("The client sends SYN first.", "notes", rag_service.GLOBAL_SCOPE, None, "notes.txt")
    monkeypatch.setattr(rag_service, "collect_chunks", lambda *a, **k: [chunk])
    assessment = m.Assessment(id="11111111-1111-1111-1111-111111111111", subject_id="22222222-2222-2222-2222-222222222222")

    assert rag_service.index_assessment(None, assessment, rag_service.get_rag(), None) == {"status": "INDEXED", "chunks": 1}
    found = rag_service.retrieve(rag_service.get_rag(), str(assessment.id), "Q1a", "Who sends SYN?")

    assert (found.status, [c["text"] for c in found.chunks]) == ("USED", [chunk.text])


def test_a_server_gets_a_client_of_its_own_each_time(monkeypatch):
    monkeypatch.setenv("QDRANT_URL", "http://localhost:1")
    monkeypatch.setattr(rag_service, "_rag_override", None)
    assert rag_service.get_rag().client is not rag_service.get_rag().client

"""Approved-material RAG: extraction -> chunking -> embeddings -> Qdrant ->
metadata-filtered retrieval. Only faculty-approved material of the same
assessment is ever retrieved. If Qdrant/embeddings are unavailable we say so
(status UNAVAILABLE) -- RAG is never pretended."""
import logging
import os
import uuid
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Callable, Dict, List, Optional, Protocol, Sequence

from backend.app.db import models as m
from backend.app.services.personal_data import without_identifiers

logger = logging.getLogger(__name__)

GLOBAL_SCOPE = "*"
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")
EMBED_BATCH = 100  # texts in one call: more are refused by the provider
UPSERT_BATCH = 64  # points in one request: a large assessment would exceed the vector store's request limit
QDRANT_TIMEOUT_SECONDS = 30
_NS = uuid.UUID("6f1b7c0e-3b1d-4c55-9a77-0d5b6f7a1e11")


class RAGUnavailableError(RuntimeError):
    pass


class Embedder(Protocol):
    def embed(self, texts: Sequence[str]) -> List[List[float]]: ...


class GeminiEmbedder:
    def embed(self, texts: Sequence[str]) -> List[List[float]]:
        from backend.app.services import evaluation_service
        vectors: List[List[float]] = []
        try:
            client = evaluation_service.get_client()
            for at in range(0, len(texts), EMBED_BATCH):
                batch = list(texts[at:at + EMBED_BATCH])
                found = client.models.embed_content(model=EMBED_MODEL, contents=batch).embeddings or []
                if len(found) != len(batch):  # a vector would belong to another text
                    raise RAGUnavailableError(f"The embedding service answered {len(found)} of {len(batch)} texts.")
                vectors += [list(e.values) for e in found]
        except RAGUnavailableError:
            raise
        except Exception as exc:  # provider/key/network: surface as unavailable, never fake vectors
            raise RAGUnavailableError(f"Embedding service unavailable: {type(exc).__name__}") from exc
        return vectors


@dataclass
class RAG:
    client: object  # qdrant_client.QdrantClient
    embedder: Embedder
    collection: str = field(default_factory=lambda: os.getenv("QDRANT_COLLECTION", "snaptix_approved_material"))


_rag_override: Optional[RAG] = None


def set_rag(rag: Optional[RAG]) -> None:
    """Test/DI hook."""
    global _rag_override
    _rag_override = rag


@lru_cache(maxsize=1)
def in_memory_client():
    """QDRANT_URL=:memory: is one index until the process ends. A client for each request would find nothing of the approval."""
    from qdrant_client import QdrantClient
    return QdrantClient(":memory:")


def get_rag() -> Optional[RAG]:
    """None => retrieval unavailable (QDRANT_URL unset or client creation failed)."""
    if _rag_override is not None:
        return _rag_override
    url = os.getenv("QDRANT_URL")
    if not url:
        return None
    try:
        from qdrant_client import QdrantClient
        client = in_memory_client() if url == ":memory:" else QdrantClient(
            url=url, api_key=os.getenv("QDRANT_API_KEY") or None, timeout=QDRANT_TIMEOUT_SECONDS)
        return RAG(client=client, embedder=GeminiEmbedder())
    except Exception:
        logger.exception("Qdrant client init failed")
        return None


def chunk_text(text: str, size: int = 900, overlap: int = 120) -> List[str]:
    text = " ".join(text.split())
    if not text:
        return []
    chunks, i = [], 0
    while i < len(text):
        chunks.append(text[i:i + size])
        if i + size >= len(text):
            break
        i += size - overlap
    return chunks


@dataclass
class ChunkRecord:
    text: str
    doc_type: str
    scope: str
    document_id: Optional[str]
    source: str
    version: int = 1


def _ensure_collection(rag: RAG, dim: int) -> None:
    from qdrant_client.models import Distance, VectorParams
    try:
        if not rag.client.collection_exists(rag.collection):
            try:
                rag.client.create_collection(rag.collection, vectors_config=VectorParams(size=dim, distance=Distance.COSINE))
            except Exception:
                if not rag.client.collection_exists(rag.collection):  # else another approval made it just now
                    raise
        size = getattr(rag.client.get_collection(rag.collection).config.params.vectors, "size", dim)
        if size != dim:
            raise RAGUnavailableError(f"The vector store holds vectors of length {size}, and EMBEDDING_MODEL makes {dim}. Set "
                                      "QDRANT_COLLECTION to a new name, then approve every assessment again.")
    except RAGUnavailableError:
        raise
    except Exception as exc:
        raise RAGUnavailableError(f"Vector store unavailable: {type(exc).__name__}") from exc


def _assessment_filter(assessment_id: str, scopes: Optional[Sequence[str]] = None):
    from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue
    must = [FieldCondition(key="assessment_id", match=MatchValue(value=assessment_id))]
    if scopes is not None:
        must.append(FieldCondition(key="approved", match=MatchValue(value=True)))
        must.append(FieldCondition(key="scope", match=MatchAny(any=list(scopes))))
    return Filter(must=must)


class _EmbeddedAhead:
    """Embeds `texts` at once and gives those vectors later. A text that was not among them is embedded when asked for. After
    a failure it does not try again: the caller would wait for the provider a second time, now holding rows."""

    def __init__(self, embedder: Embedder, texts: Sequence[str]):
        self._embedder, self._vectors, self._error = embedder, {}, None
        try:
            self._add(texts)
        except Exception as exc:
            self._error = exc

    def _add(self, texts: Sequence[str]) -> None:
        new = [t for t in dict.fromkeys(texts) if t not in self._vectors]
        if new:
            self._vectors.update(zip(new, self._embedder.embed(new)))

    def embed(self, texts: Sequence[str]) -> List[List[float]]:
        if self._error is not None:
            raise self._error
        self._add(texts)
        return [self._vectors[t] for t in texts]


def embed_ahead(db, assessment: m.Assessment, rag: Optional[RAG], read_text: Callable[[m.Document], str]) -> Optional[RAG]:
    """Ask the embedding service, which can take a minute, for what approving this assessment now would index, before the
    approval takes any row. Give the result to index_assessment()."""
    if rag is None:
        return None
    chunks = collect_chunks(db, assessment, read_text, approving=True)
    return replace(rag, embedder=_EmbeddedAhead(rag.embedder, [c.text for c in chunks]))


def _question_chunks(sq: m.SubQuestion, *, approving: bool = False) -> List[ChunkRecord]:
    """The question, its model answer and its criteria as they are now, as far as they are approved."""
    out: List[ChunkRecord] = []
    if not (sq.text.strip() and sq.model_answer is not None if approving else sq.approved):
        return out
    if sq.text:
        out.append(ChunkRecord(f"Question {sq.full_id}: {sq.text}", "question", sq.full_id, None, "question_paper"))
    ma = sq.model_answer
    if ma and (approving or ma.approved):
        for c in chunk_text(ma.text):
            out.append(ChunkRecord(c, "model_answer", sq.full_id,
                                   str(ma.source_document_id) if ma.source_document_id else None,
                                   f"model_answer {sq.full_id}", ma.version))
    if sq.rubric and (approving or sq.rubric.approved):
        text = "; ".join(f"{c.code}: {c.description} ({c.max_marks:g})" for c in sq.rubric.criteria)
        out.append(ChunkRecord(f"Rubric {sq.full_id}: {text}", "rubric", sq.full_id, None, f"rubric {sq.full_id}"))
    return out


def collect_chunks(db, assessment: m.Assessment, read_text: Callable[[m.Document], str], *,
                   approving: bool = False) -> List[ChunkRecord]:
    """Only APPROVED items become chunks. `approving`: those an approval now would approve. Contacts, and names and numbers with a
    label, are taken out of the documents: the embedding service and the AI are given these texts."""
    out: List[ChunkRecord] = []
    for q in db.query(m.Question).filter_by(assessment_id=assessment.id):
        for sq in q.subquestions:
            out += _question_chunks(sq, approving=approving)
    asked = "\n".join(c.text for c in out)
    for doc in db.query(m.Document).filter(
        m.Document.assessment_id == assessment.id,
        m.Document.kind.in_(["reference", "notes", "lecture_notes", "pyq"]),
        *(() if approving else (m.Document.approved.is_(True),)),
    ):
        for c in chunk_text(without_identifiers(read_text(doc), keep=asked).text):
            out.append(ChunkRecord(c, doc.kind, GLOBAL_SCOPE, str(doc.id), doc.filename, doc.version))
    return out



def index_assessment(db, assessment: m.Assessment, rag: Optional[RAG], read_text: Callable[[m.Document], str]) -> Dict:
    """Idempotent: replaces all points of this assessment. Returns {status, chunks}. What was indexed before is deleted last,
    once everything new is stored: a failure on the way leaves the earlier notes in place, not nothing."""
    if rag is None:
        return {"status": "UNAVAILABLE", "chunks": 0, "detail": "Vector store not configured (QDRANT_URL)."}
    chunks = collect_chunks(db, assessment, read_text)
    try:
        from qdrant_client.models import Filter, FilterSelector, HasIdCondition, PointStruct
        if not chunks:
            return {"status": "EMPTY", "chunks": 0, "detail": "No approved material to index."}
        vectors = rag.embedder.embed([c.text for c in chunks])
        _ensure_collection(rag, len(vectors[0]))
        points = [
            PointStruct(
                id=str(uuid.uuid5(_NS, f"{assessment.id}:{i}:{c.doc_type}:{c.scope}:{c.text[:64]}")),
                vector=v,
                payload={"assessment_id": str(assessment.id), "subject_id": str(assessment.subject_id),
                         "document_id": c.document_id, "doc_type": c.doc_type, "scope": c.scope,
                         "approved": True, "version": c.version, "source": c.source, "text": c.text},
            )
            for i, (c, v) in enumerate(zip(chunks, vectors))
        ]
        for at in range(0, len(points), UPSERT_BATCH):
            rag.client.upsert(rag.collection, points=points[at:at + UPSERT_BATCH])
        earlier = Filter(must=_assessment_filter(str(assessment.id)).must, must_not=[HasIdCondition(has_id=[p.id for p in points])])
        rag.client.delete(rag.collection, points_selector=FilterSelector(filter=earlier))
        return {"status": "INDEXED", "chunks": len(points)}
    except RAGUnavailableError as exc:
        return {"status": "UNAVAILABLE", "chunks": 0, "detail": str(exc)}
    except Exception as exc:
        logger.exception("Indexing failed")
        return {"status": "UNAVAILABLE", "chunks": 0, "detail": f"Indexing failed: {type(exc).__name__}"}


@dataclass
class Retrieval:
    status: str  # USED | NO_MATCH | UNAVAILABLE
    chunks: List[Dict] = field(default_factory=list)  # {ref, point_id, source, doc_type, scope, document_id, score, text}
    detail: str = ""


def approved_only(db, sq: m.SubQuestion, retrieval: Retrieval) -> Retrieval:
    """Without passages that are not approved now. The index can be behind: it is written just before an approval is committed,
    and when the vector store or the embedding service fails, an approval goes through and the earlier passages stay. So a
    passage of this question must read as the question, model answer or criteria do now, and one of a document must belong
    to an approved document (whose text never changes)."""
    if not retrieval.chunks:
        return retrieval
    approved = {str(i) for (i,) in db.query(m.Document.id).filter_by(assessment_id=sq.question.assessment_id, approved=True)}
    current = {(c.doc_type, c.text) for c in _question_chunks(sq)}
    kept = [c for c in retrieval.chunks
            if (c["document_id"] in approved if c["scope"] == GLOBAL_SCOPE else (c["doc_type"], c["text"]) in current)]
    if len(kept) == len(retrieval.chunks):
        return retrieval
    logger.warning("Question %s: %d indexed passages that are not approved now were left out.", sq.id, len(retrieval.chunks) - len(kept))
    return replace(retrieval, chunks=kept, status="USED" if kept else "NO_MATCH",
                   detail="" if kept else "No approved material matched.")


def retrieve(rag: Optional[RAG], assessment_id: str, subquestion_full_id: str, query: str, k: int = 4) -> Retrieval:
    if rag is None:
        return Retrieval("UNAVAILABLE", detail="Vector store not configured.")
    try:
        vec = rag.embedder.embed([query])[0]
        if not rag.client.collection_exists(rag.collection):
            return Retrieval("NO_MATCH", detail="Nothing indexed for this assessment.")
        res = rag.client.query_points(rag.collection, query=vec, limit=k, with_payload=True,
                                      query_filter=_assessment_filter(assessment_id, [subquestion_full_id, GLOBAL_SCOPE]))
        pts = res.points
    except RAGUnavailableError as exc:
        return Retrieval("UNAVAILABLE", detail=str(exc))
    except Exception as exc:
        logger.warning("Retrieval failed: %s", exc)
        return Retrieval("UNAVAILABLE", detail=f"Retrieval failed: {type(exc).__name__}")
    if not pts:
        return Retrieval("NO_MATCH", detail="No approved material matched.")
    chunks = [{"ref": f"S{i + 1}", "point_id": str(p.id), "source": p.payload.get("source", ""),
               "doc_type": p.payload.get("doc_type", ""), "scope": p.payload.get("scope", ""),
               "document_id": p.payload.get("document_id"), "score": round(float(p.score), 4),
               "text": p.payload.get("text", "")} for i, p in enumerate(pts)]
    return Retrieval("USED", chunks)

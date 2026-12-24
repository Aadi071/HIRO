"""Ingestion: turn a document's text into embedded, searchable chunks.

chunk_text is a pure, testable splitter (fixed-size windows with overlap so a fact
spanning a boundary is still retrievable). ingest_document runs on the worker.
"""
import uuid

from openai import OpenAI

from .. import config
from ..db.base import get_session
from ..db.repositories import DocumentRepository
from . import db

_client = OpenAI(base_url=config.BASE_URL, api_key=config.API_KEY)


def chunk_text(text: str, size: int | None = None, overlap: int | None = None) -> list[str]:
    """Split text into overlapping character windows on sensible boundaries."""
    size = size or config.KNOWLEDGE_CHUNK_SIZE
    overlap = overlap or config.KNOWLEDGE_CHUNK_OVERLAP
    text = text.strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]

    chunks: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + size, n)
        # Prefer to break on a paragraph/sentence/space near the window end.
        if end < n:
            window = text[start:end]
            for sep in ("\n\n", "\n", ". ", " "):
                idx = window.rfind(sep)
                if idx > size * 0.5:  # only if it doesn't shrink the chunk too much
                    end = start + idx + len(sep)
                    break
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return chunks


def _embed(text: str) -> str:
    vec = _client.embeddings.create(model=config.EMBED_MODEL, input=text).data[0].embedding
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


def ingest_document(document_id: str) -> int:
    """Chunk + embed a document's text into knowledge_chunks. Returns chunk count."""
    init = db.init_chunks
    init()
    doc_uuid = uuid.UUID(document_id)

    with get_session() as s:
        doc = DocumentRepository(s).get(doc_uuid)
        if doc is None:
            return 0
        raw_text = doc.raw_text or ""
        collection_id = str(doc.collection_id)

    try:
        chunks = chunk_text(raw_text)
        with db.connect() as conn, conn.cursor() as cur:
            # Replace any previous chunks for this document (safe re-ingest).
            cur.execute("DELETE FROM knowledge_chunks WHERE document_id = %s", (document_id,))
            for i, chunk in enumerate(chunks):
                cur.execute(
                    "INSERT INTO knowledge_chunks "
                    "(document_id, collection_id, chunk_index, content, embedding) "
                    "VALUES (%s, %s, %s, %s, %s::vector)",
                    (document_id, collection_id, i, chunk, _embed(chunk)),
                )
            conn.commit()
        _set_status(doc_uuid, "ready")
        return len(chunks)
    except Exception:
        _set_status(doc_uuid, "failed")
        return 0


def _set_status(document_id: uuid.UUID, status: str) -> None:
    with get_session() as s:
        DocumentRepository(s).set_status(document_id, status)

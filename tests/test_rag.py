"""RAG: chunking, tool registration + user_id threading, ingest job routing."""
import fakeredis

from src import bus
from src.knowledge.ingest import chunk_text
from src.tools import registry


def test_chunk_text_short_is_single():
    assert chunk_text("just a little text") == ["just a little text"]


def test_chunk_text_empty():
    assert chunk_text("   ") == []


def test_chunk_text_splits_long_with_bounded_sizes():
    text = ("Sentence number %d is here. " % 0) * 200  # ~5000+ chars
    chunks = chunk_text(text, size=500, overlap=80)
    assert len(chunks) > 1
    assert all(0 < len(c) <= 500 + 5 for c in chunks)  # tolerate boundary rounding


def test_knowledge_tool_registered():
    names = [t["function"]["name"] for t in registry.TOOLS]
    assert "knowledge_search" in names


def test_dispatch_threads_user_id(monkeypatch):
    seen = {}
    monkeypatch.setitem(
        registry._IMPLS, "knowledge_search", lambda args, uid: seen.update(uid=uid) or "ok"
    )
    # fresh breaker so prior state doesn't interfere
    from src.resilience.circuit_breaker import CircuitBreaker

    monkeypatch.setitem(registry._BREAKERS, "knowledge_search", CircuitBreaker("knowledge_search"))
    registry.dispatch("knowledge_search", {"query": "x"}, user_id="user-99")
    assert seen["uid"] == "user-99"


def test_ingest_job_type_routing():
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    bus.enqueue_ingest(r, {"document_id": "d1"})
    bus.enqueue_turn(r, {"run_id": "r1"})
    j1 = bus.pop_turn(r, timeout=1)
    j2 = bus.pop_turn(r, timeout=1)
    assert j1["type"] == "ingest" and j1["document_id"] == "d1"
    assert j2["type"] == "turn" and j2["run_id"] == "r1"

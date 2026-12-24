"""HIRO agent worker (Phase 2).

Consumes turn jobs from Redis, runs the agent loop for a conversation, and
publishes each step to the run's event log (which the API relays as SSE). Workers
are stateless and identical, so you scale throughput by running more of them:

    python -m src.worker

A crashed worker just means its job wasn't acked (with the simple BLPOP queue,
in-flight jobs are lost on crash — upgrading to Redis Streams with consumer-group
acks is the noted next step for at-least-once delivery).
"""
import time
import uuid

from redis.exceptions import RedisError

from . import bus, config, scheduler
from .agent import Agent
from .db.base import get_session
from .db.repositories import MessageRepository
from .knowledge.ingest import ingest_document
from .memory.consolidation import maybe_consolidate
from .memory.curiosity import harvest_interests, learn_cycle, maybe_idle_learn
from .memory.store import get_memory
from .model_router import ModelRouter
from .tools import registry


def _load_history(conversation_id: uuid.UUID) -> list[dict]:
    """Load the conversation as [{role, content}], ending with the newest user msg."""
    with get_session() as s:
        msgs = MessageRepository(s).list_for_conversation(conversation_id)
        return [{"role": m.role, "content": m.content} for m in msgs]


def _save_assistant(conversation_id: uuid.UUID, content: str) -> None:
    with get_session() as s:
        MessageRepository(s).add(conversation_id, "assistant", content)


def handle_job(r, job: dict) -> None:
    run_id = job["run_id"]
    conversation_id = uuid.UUID(job["conversation_id"])
    user_id = job["user_id"]

    def on_event(kind: str, text: str) -> None:
        bus.push_event(r, run_id, {"type": kind, "text": text})

    try:
        history = _load_history(conversation_id)
        agent = Agent(on_event=on_event)
        answer = agent.run_chat(history, user_id)
        _save_assistant(conversation_id, answer)
        bus.push_event(r, run_id, {"type": "final", "text": answer})
        _harvest(r, history, answer, user_id)  # feed self-propelled curiosity
    except Exception as e:
        bus.push_event(r, run_id, {"type": "error", "text": str(e)})


def _harvest(r, history: list[dict], answer: str, user_id: str) -> None:
    """After answering, queue topics HIRO was fuzzy on for later idle study."""
    if not config.IDLE_LEARN:
        return
    try:
        goal = next((m["content"] for m in reversed(history) if m.get("role") == "user"), "")
        client, model = ModelRouter().for_task("heavy")
        for topic in harvest_interests(client, model, goal, answer):
            bus.push_interest(r, user_id, topic)
    except Exception:
        pass


def handle_ingest(job: dict) -> None:
    """Chunk + embed an uploaded document into the knowledge base."""
    n = ingest_document(job["document_id"])
    # New content just landed — drop cached knowledge_search results so the next
    # search hits the updated corpus instead of a stale cache entry.
    registry.clear_cache()
    print(f"  ingested document {job['document_id']} -> {n} chunk(s)")


def handle_curiosity(job: dict) -> None:
    """Run a self-learning cycle: deep-dive topics and store what HIRO learns."""
    mem = get_memory()
    if mem is None:
        print("  curiosity skipped — memory unavailable")
        return
    client, model = ModelRouter().for_task("heavy")
    # Ground deep dives in web search when a key is configured.
    search_fn = None
    if config.TAVILY_API_KEY:
        from .tools.web_search import web_search

        search_fn = web_search
    n = int(job.get("n") or config.LEARN_TOPICS_PER_CYCLE)
    result = learn_cycle(job["user_id"], client, model, mem, n=n, search_fn=search_fn)
    print(f"  learned {result['facts']} fact(s) across topics: {', '.join(result['topics'])}")


def main() -> None:
    r = bus.get_redis()
    # Warm the local model up front so the first user turn isn't a cold-load.
    if config.WARMUP_ON_START:
        print("  warming up model…", end="", flush=True)
        ok = ModelRouter().warmup()
        print(" ready." if ok else " skipped (server not ready / hosted).")
    print("HIRO worker started — waiting for jobs…")
    while True:
      try:
        # Cheap check each loop: fire the daily self-learning cycle when due.
        try:
            scheduler.maybe_run_learning(r)
        except Exception:
            pass
        job = bus.pop_turn(r, timeout=5)
        if job is None:
            # Idle: self-propelled curiosity — study one queued interest if it's time.
            try:
                learned = maybe_idle_learn(r)
                if learned:
                    src = learned.get("source", "idle")
                    print(f"  [curiosity/{src}] studied '{learned['topic']}' -> +{learned['facts']} fact(s)")
            except Exception:
                pass
            try:
                slept = maybe_consolidate(r)
                if slept and (slept["facts"] or slept["lessons"] or slept["edges"] or slept.get("pruned")):
                    print(
                        f"  [sleep] consolidated -> +{slept['facts']} fact(s), "
                        f"+{slept['lessons']} lesson(s), +{slept['edges']} link(s), "
                        f"forgot {slept.get('pruned', 0)}"
                    )
            except Exception:
                pass
            continue
        job_type = job.get("type", "turn")
        if job_type == "ingest":
            print(f"  processing ingest {job['document_id']}")
            handle_ingest(job)
        elif job_type == "curiosity":
            print(f"  processing curiosity cycle for {job['user_id']}")
            handle_curiosity(job)
        else:
            print(f"  processing run {job['run_id']}")
            handle_job(r, job)
      except RedisError:
        # Redis restarted / briefly unreachable — wait and retry instead of dying.
        print("  [worker] Redis unavailable, retrying in 3s… (is 'docker compose up -d' running?)")
        time.sleep(3)
      except Exception as e:
        # Never let one bad job kill the worker.
        print(f"  [worker] error: {e}")
        time.sleep(1)


if __name__ == "__main__":
    main()

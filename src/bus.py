"""Redis bus — the decoupling layer between the API and the agent workers.

Three jobs, all over one shared Redis so any API replica and any worker can
cooperate without in-process state:

  1. Turn queue  — the API RPUSHes a turn job; a worker BLPOPs it.
  2. Event log   — the worker RPUSHes each step of a run to a per-run list; the
     API's SSE endpoint BLPOPs from that list and relays to the browser. Using a
     durable list (not bare pub/sub) means no events are lost to a subscribe race.
  3. Run owner   — a short-lived run_id -> user_id mapping so the stream endpoint
     can authorize that the caller owns the run it's trying to read.

Everything is keyed so it works identically across many API/worker replicas.
"""
import json

import redis
from redis.exceptions import TimeoutError as RedisTimeoutError

from . import config

QUEUE_KEY = "hiro:turns"
_EVENT_TTL = 3600  # seconds a run's event log / owner mapping lives


def get_redis() -> redis.Redis:
    return redis.from_url(config.REDIS_URL, decode_responses=True)


def _events_key(run_id: str) -> str:
    return f"hiro:run:{run_id}:events"


def _owner_key(run_id: str) -> str:
    return f"hiro:run:{run_id}:owner"


# --- job queue (turns + ingest jobs share one queue; workers dispatch on 'type') ---
def enqueue_turn(r: redis.Redis, job: dict) -> None:
    job = {**job, "type": "turn"}
    r.rpush(QUEUE_KEY, json.dumps(job))


def enqueue_ingest(r: redis.Redis, job: dict) -> None:
    job = {**job, "type": "ingest"}
    r.rpush(QUEUE_KEY, json.dumps(job))


def enqueue_curiosity(r: redis.Redis, job: dict) -> None:
    job = {**job, "type": "curiosity"}
    r.rpush(QUEUE_KEY, json.dumps(job))


# --- self-propelled curiosity queue (topics HIRO wants to study on its own) ---
INTEREST_KEY = "hiro:curiosity"


def push_interest(r: redis.Redis, user_id: str, topic: str) -> None:
    r.rpush(INTEREST_KEY, json.dumps({"user_id": user_id, "topic": topic}))


def pop_interest(r: redis.Redis) -> dict | None:
    v = r.lpop(INTEREST_KEY)
    return json.loads(v) if v else None


def pop_turn(r: redis.Redis, timeout: int = 5) -> dict | None:
    # redis-py sets the socket read-timeout to the BLPOP block duration, so an
    # empty-queue timeout can surface as RedisTimeoutError — treat it as "no job".
    try:
        item = r.blpop(QUEUE_KEY, timeout=timeout)
    except RedisTimeoutError:
        return None
    if item is None:
        return None
    _key, payload = item
    return json.loads(payload)


# --- per-run event log ---
def push_event(r: redis.Redis, run_id: str, event: dict) -> None:
    key = _events_key(run_id)
    r.rpush(key, json.dumps(event))
    r.expire(key, _EVENT_TTL)


def pop_event(r: redis.Redis, run_id: str, timeout: int = 30) -> dict | None:
    try:
        item = r.blpop(_events_key(run_id), timeout=timeout)
    except RedisTimeoutError:
        return None
    if item is None:
        return None
    _key, payload = item
    return json.loads(payload)


# --- rate limiting (fixed-window counter) ---
def rate_limit_allow(r: redis.Redis, key: str, limit: int, window: int) -> bool:
    """Return True if this key is under `limit` requests in the current `window` seconds.

    Fixed-window counter: INCR the key, set its TTL on first hit. Simple and cheap;
    upgrade to a sliding window / token bucket if burst smoothing matters.
    """
    try:
        count = r.incr(key)
        if count == 1:
            r.expire(key, window)
        return count <= limit
    except Exception:
        return True  # fail open: don't block traffic if Redis hiccups


# --- run ownership (for stream authorization) ---
def set_run_owner(r: redis.Redis, run_id: str, user_id: str) -> None:
    r.set(_owner_key(run_id), user_id, ex=_EVENT_TTL)


def get_run_owner(r: redis.Redis, run_id: str) -> str | None:
    return r.get(_owner_key(run_id))

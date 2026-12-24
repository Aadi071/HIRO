"""Self-propelled curiosity: interest queue + idle-learn budgeting + harvest parsing."""
import fakeredis

from src import bus, config
from src.memory import curiosity


def test_interest_queue_roundtrip():
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    bus.push_interest(r, "u1", "vector databases")
    bus.push_interest(r, "u1", "raft consensus")
    assert bus.pop_interest(r) == {"user_id": "u1", "topic": "vector databases"}
    assert bus.pop_interest(r) == {"user_id": "u1", "topic": "raft consensus"}
    assert bus.pop_interest(r) is None


def test_idle_learn_disabled(monkeypatch):
    monkeypatch.setattr(config, "IDLE_LEARN", False)
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    bus.push_interest(r, "u1", "x")
    assert curiosity.maybe_idle_learn(r) is None


def test_idle_learn_respects_interval(monkeypatch):
    monkeypatch.setattr(config, "IDLE_LEARN", True)
    monkeypatch.setattr(config, "IDLE_LEARN_INTERVAL_SEC", 180)
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    r.set(curiosity.IDLE_LAST_KEY, "1000")
    bus.push_interest(r, "u1", "x")
    # only 10s later -> too soon, must not consume the queued interest
    assert curiosity.maybe_idle_learn(r, now=1010) is None
    assert bus.pop_interest(r) == {"user_id": "u1", "topic": "x"}  # still queued


def test_idle_learn_empty_queue_is_quiet(monkeypatch):
    monkeypatch.setattr(config, "IDLE_LEARN", True)
    monkeypatch.setattr(config, "IDLE_LEARN_INTERVAL_SEC", 0)
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    assert curiosity.maybe_idle_learn(r, now=9999) is None  # nothing queued -> None


class _FrontierMemory:
    """Fake memory: a graph where 'Flowline' is well-connected, 'SKIP LOCKED' shallow."""

    def all_edges(self, user_id, limit=200):
        return [
            ("Flowline", "uses", "Postgres", 3.0),
            ("Flowline", "written in", "Go", 2.0),
            ("Postgres", "supports", "SKIP LOCKED", 1.0),
        ]

    def list_by_tier(self, user_id, tier, limit=8):
        return [{"content": "Flowline is a job queue"}]


class _TopicClient:
    def __init__(self, out):
        o = out

        class _Chat:
            class completions:
                @staticmethod
                def create(**kw):
                    return type("R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": o})})]})

        self.chat = _Chat()


def test_pick_frontier_topic_generates_from_gaps():
    topic = curiosity.pick_frontier_topic(
        _TopicClient("SKIP LOCKED internals"), "m", _FrontierMemory(), "u1"
    )
    assert topic == "SKIP LOCKED internals"


def test_frontier_cold_start_uses_seed():
    class _Empty:
        def all_edges(self, u, limit=200):
            return []

        def list_by_tier(self, u, t, limit=8):
            return []

    topic = curiosity.pick_frontier_topic(_TopicClient('["Distributed systems"]'), "m", _Empty(), "u1")
    assert topic == "Distributed systems"


def test_frontier_disabled_stays_quiet(monkeypatch):
    monkeypatch.setattr(config, "IDLE_LEARN", True)
    monkeypatch.setattr(config, "IDLE_LEARN_INTERVAL_SEC", 999)  # queue path not due
    monkeypatch.setattr(config, "IDLE_FRONTIER", False)          # intrinsic off
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    r.set(curiosity.IDLE_LAST_KEY, "999999999999")
    assert curiosity.maybe_idle_learn(r, now=1000) is None


def test_harvest_parses_topics():
    class _Client:
        def __init__(self):
            class _Chat:
                class completions:
                    @staticmethod
                    def create(**kw):
                        c = '["error handling in Go","idempotency keys"]'
                        return type("R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": c})})]})

            self.chat = _Chat()

    assert curiosity.harvest_interests(_Client(), "m", "goal", "answer") == [
        "error handling in Go",
        "idempotency keys",
    ]

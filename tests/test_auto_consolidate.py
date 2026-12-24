"""Self-triggering consolidation gating (disabled / not-yet-due)."""
import fakeredis

from src import config
from src.memory import consolidation


def _r():
    return fakeredis.FakeStrictRedis(decode_responses=True)


def test_disabled_returns_none(monkeypatch):
    monkeypatch.setattr(config, "CONSOLIDATE_AUTO", False)
    assert consolidation.maybe_consolidate(_r()) is None


def test_not_due_returns_none(monkeypatch):
    monkeypatch.setattr(config, "CONSOLIDATE_AUTO", True)
    monkeypatch.setattr(config, "CONSOLIDATE_INTERVAL_SEC", 900)
    r = _r()
    r.set(consolidation.CONSOLIDATE_LAST_KEY, "1000")
    assert consolidation.maybe_consolidate(r, now=1100) is None  # only 100s later


def test_due_but_no_users_is_safe(monkeypatch):
    # When due but there are no users (or DB unavailable), it must not raise.
    monkeypatch.setattr(config, "CONSOLIDATE_AUTO", True)
    monkeypatch.setattr(config, "CONSOLIDATE_INTERVAL_SEC", 0)
    monkeypatch.setattr("src.scheduler._all_user_ids", lambda: [])
    assert consolidation.maybe_consolidate(_r(), now=9999) is None


# --- consolidate() bounds storage: prunes episodes + forgets faded memories ---
class _Client:
    class chat:
        class completions:
            @staticmethod
            def create(**kw):
                sysmsg = kw["messages"][0]["content"]
                if "consolidation" in sysmsg:
                    c = '{"facts": ["A durable fact"], "lessons": ["A lesson"]}'
                elif "analogy" in sysmsg:
                    c = "NONE"
                else:  # concept relationships
                    c = "[]"
                return type("R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": c})})]})


class _Mem:
    def __init__(self):
        self.decayed = False
        self.pruned = self.forgot = 0

    def recent_episodes(self, u, limit=30):
        return ["episode one", "episode two"]

    def write(self, c, u, **kw):
        return True

    def store_lesson(self, l, u, source="reflection"):
        return True

    def add_edges(self, u, t):
        return len(t)

    def decay(self, u):
        self.decayed = True

    def prune_episodes(self, u, keep):
        self.pruned = 5
        return 5

    def forget(self, u, floor, unused_days):
        self.forgot = 3
        return 3


def test_consolidate_bounds_storage():
    mem = _Mem()
    res = consolidation.consolidate("u1", _Client(), "m", mem)
    assert mem.decayed is True
    assert res["pruned"] == 8  # 5 episodes capped + 3 faded forgotten
    assert res["facts"] == 1 and res["lessons"] == 1

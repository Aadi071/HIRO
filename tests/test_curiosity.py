"""Curiosity engine: parsing + a full learn_cycle with fakes (no DB/model/network)."""
from src.memory.curiosity import _parse_dive, _parse_list, learn_cycle


def test_parse_list():
    assert _parse_list('["a","b","c"]') == ["a", "b", "c"]
    assert _parse_list("Topics: [\"x\"] yay") == ["x"]
    assert _parse_list("nope") == []


def test_parse_dive():
    d = _parse_dive('{"meaning":"m","mechanism":"w","capabilities":"c","facts":["f1","f2"]}')
    assert d["meaning"] == "m" and d["facts"] == ["f1", "f2"]
    assert _parse_dive("garbage") == {}


# --- learn_cycle end to end with mocked model + fake memory ---
class _Resp:
    def __init__(self, content):
        self.choices = [type("C", (), {"message": type("M", (), {"content": content})})]


class _ScriptedClient:
    """Returns topics for the first call, then a dive JSON, then triples, alternating."""

    def __init__(self):
        self.n = 0

        class _Chat:
            class completions:
                @staticmethod
                def create(**kw):
                    # Inspect the system prompt to decide what to return.
                    sys_msg = kw["messages"][0]["content"]
                    if "curiosity module" in sys_msg:
                        return _Resp('["Vector databases","Raft consensus"]')
                    if "focused study" in sys_msg:
                        return _Resp('{"meaning":"x","mechanism":"y","capabilities":"z","facts":["Fact A about it","Fact B about it"]}')
                    if "analogy" in sys_msg:
                        return _Resp("like a filing cabinet")
                    if "triples" in sys_msg or "relationships" in sys_msg:
                        return _Resp('[["a","relates to","b"]]')
                    return _Resp("NONE")

        self.chat = _Chat()


class _FakeMemory:
    def __init__(self):
        self.written = []
        self.edges = []

    def list_by_tier(self, uid, tier, limit=15):
        return []

    def write(self, content, user_id, tier="semantic", importance=1.0, narrative=None, **kw):
        self.written.append((content, tier, importance))
        return True

    def add_edges(self, user_id, triples):
        self.edges += triples
        return len(triples)


def test_learn_cycle_stores_facts_and_edges():
    mem = _FakeMemory()
    result = learn_cycle("u1", _ScriptedClient(), "m", mem, n=2)
    assert result["topics"] == ["Vector databases", "Raft consensus"]
    # 2 topics x 2 facts each = 4 facts stored, all semantic
    assert result["facts"] == 4
    assert all(tier == "semantic" for (_c, tier, _i) in mem.written)
    assert len(mem.edges) >= 1

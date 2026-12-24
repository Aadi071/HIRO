from src.memory.store import Memory, _to_vector_literal
from src.resilience.circuit_breaker import CircuitBreaker
from src.tools import registry


def test_vector_literal_format():
    assert _to_vector_literal([0.1, -0.2, 3.0]) == "[0.1,-0.2,3.0]"


def test_parse_facts_tolerates_prose_and_junk():
    assert Memory._parse_facts('["a", "b"]') == ["a", "b"]
    assert Memory._parse_facts('Sure: ["The user is Anty", "codes in Go"] done') == [
        "The user is Anty",
        "codes in Go",
    ]
    assert Memory._parse_facts("nothing here []") == []
    assert Memory._parse_facts("no json at all") == []


def test_calculator_tool_registered():
    names = [t["function"]["name"] for t in registry.TOOLS]
    assert "calculator" in names


def test_dispatch_breaker_disables_failing_tool(monkeypatch):
    calls = {"n": 0}

    def failing(args, uid=None):
        calls["n"] += 1
        return "Error: simulated failure"

    monkeypatch.setitem(registry._IMPLS, "calculator", failing)
    monkeypatch.setitem(
        registry._BREAKERS, "calculator", CircuitBreaker("calculator", threshold=3, cooldown=999)
    )

    results = [registry.dispatch("calculator", {"expression": "1+1"}) for _ in range(6)]
    # Called exactly 3 times, then the breaker opens and stops invoking the tool.
    assert calls["n"] == 3
    assert "temporarily disabled" in results[-1]


def test_dispatch_unknown_tool():
    assert registry.dispatch("nope", {}).startswith("Error: unknown tool")


def test_tool_cache_hits_skip_reexecution(monkeypatch):
    """A cached read-tool result is returned without calling the impl again."""
    registry.clear_cache()
    calls = {"n": 0}

    def counting(args, uid=None):
        calls["n"] += 1
        return f"result-{calls['n']}"

    # web_search is in _CACHEABLE; swap its impl for a counter.
    monkeypatch.setitem(registry._IMPLS, "web_search", counting)

    first = registry.dispatch("web_search", {"query": "same"}, user_id="u1")
    second = registry.dispatch("web_search", {"query": "same"}, user_id="u1")
    assert first == second == "result-1"
    assert calls["n"] == 1  # second call served from cache

    # Different args -> cache miss -> impl runs again.
    registry.dispatch("web_search", {"query": "other"}, user_id="u1")
    assert calls["n"] == 2
    registry.clear_cache()


def test_tool_cache_is_scoped_per_user(monkeypatch):
    """Cached knowledge results never leak across users (key includes user_id)."""
    registry.clear_cache()
    calls = {"n": 0}

    def counting(args, uid=None):
        calls["n"] += 1
        return f"{uid}-{calls['n']}"

    monkeypatch.setitem(registry._IMPLS, "knowledge_search", counting)
    a = registry.dispatch("knowledge_search", {"query": "q"}, user_id="alice")
    b = registry.dispatch("knowledge_search", {"query": "q"}, user_id="bob")
    assert a != b  # different users got their own executions
    assert calls["n"] == 2
    registry.clear_cache()


def test_errors_are_not_cached(monkeypatch):
    """A failed tool call must not be cached — the next call should retry."""
    registry.clear_cache()
    calls = {"n": 0}

    def flaky(args, uid=None):
        calls["n"] += 1
        return "Error: boom" if calls["n"] == 1 else "ok"

    monkeypatch.setitem(registry._IMPLS, "web_search", flaky)
    monkeypatch.setitem(
        registry._BREAKERS, "web_search", CircuitBreaker("web_search", threshold=9, cooldown=999)
    )
    assert registry.dispatch("web_search", {"query": "x"}).startswith("Error:")
    assert registry.dispatch("web_search", {"query": "x"}) == "ok"  # retried, not cached
    assert calls["n"] == 2
    registry.clear_cache()

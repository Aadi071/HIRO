"""Rate limiter + health endpoints."""
import fakeredis

from src import bus


def test_rate_limit_allows_then_blocks():
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    key = "hiro:rl:test:user1"
    allowed = [bus.rate_limit_allow(r, key, limit=3, window=60) for _ in range(5)]
    assert allowed == [True, True, True, False, False]


def test_rate_limit_separate_keys_independent():
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    assert bus.rate_limit_allow(r, "a", 1, 60) is True
    assert bus.rate_limit_allow(r, "a", 1, 60) is False
    assert bus.rate_limit_allow(r, "b", 1, 60) is True  # different key unaffected


def test_health_liveness():
    from fastapi.testclient import TestClient
    import src.api as api

    c = TestClient(api.app)
    r = c.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_health_readiness_reports_degraded_without_deps():
    from fastapi.testclient import TestClient
    import src.api as api

    c = TestClient(api.app)
    r = c.get("/health/ready")
    # No DB/Redis in the sandbox -> degraded 503 with per-component checks.
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "degraded" and "db" in body["checks"] and "redis" in body["checks"]

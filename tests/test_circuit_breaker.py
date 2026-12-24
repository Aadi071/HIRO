import time

from src.resilience.circuit_breaker import CircuitBreaker


def test_opens_after_threshold():
    cb = CircuitBreaker("t", threshold=3, cooldown=999)
    assert cb.state == "CLOSED" and cb.allow()
    cb.record_failure()
    cb.record_failure()
    assert cb.state == "CLOSED"  # not yet
    cb.record_failure()
    assert cb.state == "OPEN" and not cb.allow()


def test_half_open_recovers_on_success():
    cb = CircuitBreaker("t", threshold=1, cooldown=0.2)
    cb.record_failure()
    assert cb.state == "OPEN"
    time.sleep(0.25)
    assert cb.allow()  # transitions to HALF-OPEN
    assert cb.state == "HALF-OPEN"
    cb.record_success()
    assert cb.state == "CLOSED"


def test_half_open_failure_reopens():
    cb = CircuitBreaker("t", threshold=1, cooldown=0.2)
    cb.record_failure()
    time.sleep(0.25)
    cb.allow()  # HALF-OPEN
    cb.record_failure()
    assert cb.state == "OPEN"

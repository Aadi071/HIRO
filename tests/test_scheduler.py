"""Built-in daily learning scheduler: time-of-day trigger, once-per-day, lock, disable."""
from datetime import datetime

import fakeredis

from src import bus, config, scheduler


def _r():
    return fakeredis.FakeStrictRedis(decode_responses=True)


def test_disabled_does_nothing(monkeypatch):
    monkeypatch.setattr(config, "LEARN_AUTO", False)
    r = _r()
    assert scheduler.maybe_run_learning(r, user_ids_fn=lambda: ["u1"]) == 0
    assert r.llen(bus.QUEUE_KEY) == 0


def test_before_scheduled_time_does_not_fire(monkeypatch):
    monkeypatch.setattr(config, "LEARN_AUTO", True)
    monkeypatch.setattr(config, "LEARN_AT_HOUR", 6)
    monkeypatch.setattr(config, "LEARN_AT_MINUTE", 0)
    r = _r()
    before = datetime(2026, 8, 21, 5, 30)  # 5:30am, before 6am
    assert scheduler.maybe_run_learning(r, user_ids_fn=lambda: ["u1"], now=before) == 0
    assert r.llen(bus.QUEUE_KEY) == 0


def test_fires_after_scheduled_time_once_per_day(monkeypatch):
    monkeypatch.setattr(config, "LEARN_AUTO", True)
    monkeypatch.setattr(config, "LEARN_AT_HOUR", 6)
    monkeypatch.setattr(config, "LEARN_AT_MINUTE", 0)
    r = _r()
    at = datetime(2026, 8, 21, 6, 15)  # after 6am
    assert scheduler.maybe_run_learning(r, user_ids_fn=lambda: ["u1", "u2"], now=at) == 2
    assert r.llen(bus.QUEUE_KEY) == 2
    # same day, later -> already fired, no double run
    later = datetime(2026, 8, 21, 9, 0)
    assert scheduler.maybe_run_learning(r, user_ids_fn=lambda: ["u1", "u2"], now=later) == 0
    assert r.llen(bus.QUEUE_KEY) == 2


def test_fires_again_next_day(monkeypatch):
    monkeypatch.setattr(config, "LEARN_AUTO", True)
    monkeypatch.setattr(config, "LEARN_AT_HOUR", 6)
    monkeypatch.setattr(config, "LEARN_AT_MINUTE", 0)
    r = _r()
    scheduler.maybe_run_learning(r, user_ids_fn=lambda: ["u1"], now=datetime(2026, 8, 21, 6, 5))
    r.delete(scheduler.LOCK_KEY)  # the 300s serialization lock has long since expired
    # next calendar day, after the time -> fires again
    n = scheduler.maybe_run_learning(r, user_ids_fn=lambda: ["u1"], now=datetime(2026, 8, 22, 6, 5))
    assert n == 1

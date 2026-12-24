"""Salience scoring and consolidation parsing (no DB needed)."""
from src.memory.store import _salience
from src.memory.consolidation import _parse


def test_salience_closer_is_higher():
    near = _salience(distance=0.1, importance=1.0, age_seconds=0)
    far = _salience(distance=1.0, importance=1.0, age_seconds=0)
    assert near > far


def test_salience_recent_beats_old_when_equal_relevance():
    recent = _salience(distance=0.3, importance=1.0, age_seconds=0)
    old = _salience(distance=0.3, importance=1.0, age_seconds=60 * 86400)  # ~60 days
    assert recent > old


def test_salience_importance_breaks_ties():
    important = _salience(distance=0.3, importance=5.0, age_seconds=0)
    trivial = _salience(distance=0.3, importance=0.1, age_seconds=0)
    assert important > trivial


def test_consolidation_parse_valid():
    raw = 'Here: {"facts": ["Uses Go"], "lessons": ["Confirm the target file first"]}'
    facts, lessons = _parse(raw)
    assert facts == ["Uses Go"]
    assert lessons == ["Confirm the target file first"]


def test_consolidation_parse_garbage():
    assert _parse("no json here") == ([], [])
    assert _parse('{"facts": [], "lessons": []}') == ([], [])

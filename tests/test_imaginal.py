"""Dual-coded cognition: narrative + concept-triple parsing (no DB/model needed)."""
from src.memory.imaginal import _parse_triples, encode_narrative, extract_triples


def test_parse_triples_valid():
    raw = 'Here: [["circuit breaker","protects","service"],["fuse","is like","circuit breaker"]]'
    assert _parse_triples(raw) == [
        ["circuit breaker", "protects", "service"],
        ["fuse", "is like", "circuit breaker"],
    ]


def test_parse_triples_drops_malformed():
    raw = '[["a","b"], ["x","y","z"], "junk", ["","r","o"]]'
    assert _parse_triples(raw) == [["x", "y", "z"]]


def test_parse_triples_garbage():
    assert _parse_triples("no json") == []


class _Client:
    def __init__(self, content):
        c = content

        class _Chat:
            class completions:
                @staticmethod
                def create(**kw):
                    return type(
                        "R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": c})})]}
                    )

        self.chat = _Chat()


def test_encode_narrative_returns_analogy():
    out = encode_narrative(_Client("A circuit breaker is like a fuse box for services."), "m", "x")
    assert out == "A circuit breaker is like a fuse box for services."


def test_encode_narrative_none():
    assert encode_narrative(_Client("NONE"), "m", "x") is None


def test_extract_triples_via_client():
    out = extract_triples(_Client('[["Go","is a","language"]]'), "m", "text")
    assert out == [["Go", "is a", "language"]]

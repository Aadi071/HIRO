"""Multi-hop BFS recall, contradiction check, Mermaid diagram parsing."""
from src.memory.store import _bfs_entities
from src.memory.imaginal import _parse_diagram, encode_diagram
from src.memory.contradiction import check_contradiction


def test_bfs_multi_hop():
    edges = [("Flowline", "Postgres"), ("Postgres", "SKIP LOCKED"), ("SKIP LOCKED", "row locking")]
    # 1 hop from 'flowline' reaches Postgres; 2 hops reaches SKIP LOCKED.
    one = _bfs_entities(edges, ["flowline"], hops=1)
    two = _bfs_entities(edges, ["flowline"], hops=2)
    assert "Postgres" in one and "SKIP LOCKED" not in one
    assert "SKIP LOCKED" in two


def test_bfs_no_seed():
    assert _bfs_entities([("a", "b")], ["zzzz"], hops=2) == set()


def test_parse_diagram():
    assert _parse_diagram("```mermaid\ngraph TD; A-->B\n```") == "graph TD; A-->B"
    assert _parse_diagram("flowchart TD\n X --> Y").startswith("flowchart TD")
    assert _parse_diagram("NONE") is None
    assert _parse_diagram("just prose, no graph") is None


class _Client:
    def __init__(self, out):
        o = out

        class _Chat:
            class completions:
                @staticmethod
                def create(**kw):
                    return type("R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": o})})]})

        self.chat = _Chat()


def test_contradiction_yes_no():
    assert check_contradiction(_Client("YES"), "m", "Sky is blue", "Sky is green") is True
    assert check_contradiction(_Client("NO"), "m", "a", "b") is False


def test_encode_diagram_via_client():
    assert encode_diagram(_Client("graph TD; Idea-->Detail"), "m", "x") == "graph TD; Idea-->Detail"
    assert encode_diagram(_Client("NONE"), "m", "x") is None

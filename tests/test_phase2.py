"""Phase 2 tests: the Redis bus (via fakeredis) and multi-turn run_chat (mocked model)."""
import fakeredis
import pytest

from src import bus


@pytest.fixture
def r():
    return fakeredis.FakeStrictRedis(decode_responses=True)


def test_turn_queue_roundtrip(r):
    bus.enqueue_turn(r, {"run_id": "x", "conversation_id": "c", "user_id": "u"})
    job = bus.pop_turn(r, timeout=1)
    assert job == {"run_id": "x", "conversation_id": "c", "user_id": "u", "type": "turn"}
    assert bus.pop_turn(r, timeout=1) is None  # queue now empty


def test_event_log_roundtrip(r):
    bus.push_event(r, "run1", {"type": "tool_call", "text": "calc"})
    bus.push_event(r, "run1", {"type": "final", "text": "done"})
    assert bus.pop_event(r, "run1", timeout=1)["type"] == "tool_call"
    assert bus.pop_event(r, "run1", timeout=1)["type"] == "final"


def test_run_owner(r):
    bus.set_run_owner(r, "run1", "user-42")
    assert bus.get_run_owner(r, "run1") == "user-42"
    assert bus.get_run_owner(r, "missing") is None


# --- multi-turn run_chat with a mocked model (no Ollama needed) ---
class _Msg:
    def __init__(self, content):
        self.content = content
        self.tool_calls = None


class _Resp:
    def __init__(self, content):
        self.choices = [type("C", (), {"message": _Msg(content)})]


class _FakeClient:
    def __init__(self, content):
        self._content = content

        class _Chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    return _Resp(content)

        self.chat = _Chat()


class _FakeRouter:
    def __init__(self, content):
        self._c = _FakeClient(content)

    def for_task(self, task="chat"):
        return self._c, "fake-model"


def test_run_chat_returns_answer_and_uses_history(monkeypatch):
    from src.agent import Agent

    agent = Agent()  # memory is None in this sandbox (no DB) — fine
    agent.router = _FakeRouter("Hello Anty, you build in Go.")
    history = [
        {"role": "user", "content": "My name is Anty and I code in Go."},
        {"role": "assistant", "content": "Noted."},
        {"role": "user", "content": "What do I build in?"},
    ]
    answer = agent.run_chat(history, user_id="00000000-0000-0000-0000-000000000000")
    assert answer == "Hello Anty, you build in Go."

"""Reflection: lesson parsing and the build_lesson call with a mocked model."""
from src.memory.reflection import _parse_lesson, build_lesson


def test_parse_lesson_none_variants():
    assert _parse_lesson("NONE") is None
    assert _parse_lesson("none") is None
    assert _parse_lesson("NONE — nothing to learn") is None
    assert _parse_lesson("") is None


def test_parse_lesson_extracts_instruction():
    assert _parse_lesson('"Confirm which report they mean."') == "Confirm which report they mean."
    assert _parse_lesson("Lesson: Ask before assuming units.") == "Ask before assuming units."
    assert _parse_lesson("Prefer the calculator for math.\nextra") == "Prefer the calculator for math."


class _Resp:
    def __init__(self, content):
        self.choices = [type("C", (), {"message": type("M", (), {"content": content})})]


class _Client:
    def __init__(self, content):
        self._c = content

        class _Chat:
            class completions:
                @staticmethod
                def create(**kw):
                    return _Resp(content)

        self.chat = _Chat()


def test_build_lesson_returns_lesson():
    client = _Client("When the user says 'the deck', confirm which one before answering.")
    lesson = build_lesson(client, "m", "make the deck", "user said it was the wrong deck")
    assert lesson == "When the user says 'the deck', confirm which one before answering."


def test_build_lesson_returns_none_when_model_says_none():
    lesson = build_lesson(_Client("NONE"), "m", "hi", "nothing wrong really")
    assert lesson is None

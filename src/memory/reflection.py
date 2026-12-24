"""Reflection — turn a failure or a correction into a durable lesson.

Grounded in the Reflexion / Generative-Agents idea: an agent that writes down what
went wrong in plain language and re-reads it before similar tasks measurably stops
repeating the mistake — no model retraining needed. Lessons are stored as
'procedural' memories and recalled by the agent at the start of future tasks.

`build_lesson` is a single, guarded LLM call that returns a one-line lesson or None.
It's deliberately conservative: if there's no generalizable lesson, it says NONE, so
we don't pollute memory with noise (learning the wrong lesson is a real risk).
"""
_REFLECT_SYSTEM = (
    "You are HIRO's reflection module. You are given a task the assistant handled and a "
    "signal that it went wrong (a failure or user correction). Write ONE concise, GENERAL "
    "lesson to apply to similar future tasks, phrased as an instruction — e.g. "
    "\"When the user asks for 'the report', confirm which report they mean before answering.\" "
    "Keep it under 30 words, specific enough to be useful but general enough to reuse. "
    "If there is no genuinely useful, generalizable lesson, reply with exactly: NONE"
)


def build_lesson(client, model: str, goal: str, outcome: str) -> str | None:
    """Return a one-line lesson learned from a failed/corrected task, or None."""
    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=120,
            messages=[
                {"role": "system", "content": _REFLECT_SYSTEM},
                {"role": "user", "content": f"Task (user goal): {goal}\nWhat went wrong: {outcome}"},
            ],
        )
        text = (resp.choices[0].message.content or "").strip()
    except Exception:
        return None
    return _parse_lesson(text)


def _parse_lesson(text: str) -> str | None:
    if not text:
        return None
    # Tolerate models that wrap or preface the answer.
    cleaned = text.strip().strip('"').strip()
    if cleaned.upper().startswith("NONE") or cleaned.upper() == "NONE":
        return None
    # Take the first non-empty line; drop a leading "Lesson:" label if present.
    line = next((ln.strip() for ln in cleaned.splitlines() if ln.strip()), "")
    if line.lower().startswith("lesson:"):
        line = line.split(":", 1)[1].strip()
    return line or None

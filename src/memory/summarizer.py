"""Context management — keep a task's message history from overflowing the window.

Short-term memory (the `messages` list) grows every loop iteration, and the
context window is finite. When the history gets long we summarize the OLDEST
middle turns into a compact note and keep the most recent turns verbatim.

The one hard constraint: the tool-calling protocol requires every assistant
`tool_calls` turn to be followed by its `tool` results, and forbids orphan `tool`
messages. So `compact_messages` only ever cuts at a safe boundary — the kept tail
always begins on an `assistant` message, so no tool result is ever separated from
the call it answers. `compact_messages` is a pure function (the summarizer is
injected), which makes this boundary logic easy to unit-test without a model.
"""
from typing import Callable

from .. import config


def _render(messages: list[dict]) -> str:
    """Flatten a slice of messages into plain text for the summarizer to read."""
    lines = []
    for m in messages:
        role = m.get("role", "?")
        if role == "assistant":
            content = m.get("content") or ""
            calls = m.get("tool_calls") or []
            if calls:
                names = ", ".join(c["function"]["name"] for c in calls)
                lines.append(f"assistant: [called tools: {names}] {content}".strip())
            else:
                lines.append(f"assistant: {content}")
        elif role == "tool":
            lines.append(f"tool result: {m.get('content','')}")
        else:
            lines.append(f"{role}: {m.get('content','')}")
    return "\n".join(lines)


def summarize_history(client, model: str, messages: list[dict]) -> str:
    """LLM call that compresses a slice of history, preserving facts and results.

    `client`/`model` come from the router: summarization is a 'heavy' pass, so it
    uses the hosted model when one is configured, else the local one.
    """
    transcript = _render(messages)
    resp = client.chat.completions.create(
        model=model,
        max_tokens=300,
        messages=[
            {
                "role": "system",
                "content": (
                    "Summarize the following steps of an in-progress task concisely. "
                    "Preserve any facts discovered, tool results, and decisions the "
                    "assistant will need to finish the task. Be brief."
                ),
            },
            {"role": "user", "content": transcript},
        ],
    )
    return (resp.choices[0].message.content or "").strip()


def compact_messages(
    messages: list[dict],
    summarize_fn: Callable[[list[dict]], str],
    threshold: int,
    keep_recent: int,
) -> tuple[list[dict], bool]:
    """Return (possibly-compacted messages, did_compact).

    Layout assumed: messages[0] is the system prompt, messages[1] is the user
    goal, and the rest are assistant/tool turns. We fold the middle turns into a
    summary appended to the user goal, and keep the recent tail verbatim.
    """
    if len(messages) <= threshold:
        return messages, False
    if len(messages) < 3 or messages[0].get("role") != "system":
        return messages, False

    # Choose a cut point that keeps roughly `keep_recent` messages, then advance
    # it to the next 'assistant' message so the tail never starts on an orphan
    # tool result and never splits a tool_calls/result pair.
    start = max(2, len(messages) - keep_recent)
    while start < len(messages) and messages[start].get("role") != "assistant":
        start += 1
    if start >= len(messages):
        return messages, False

    middle = messages[2:start]
    if not middle:
        return messages, False

    summary = summarize_fn(middle)
    goal = messages[1].get("content", "")
    folded_user = {
        "role": "user",
        "content": f"{goal}\n\n(Earlier steps summarized: {summary})",
    }
    return [messages[0], folded_user, *messages[start:]], True

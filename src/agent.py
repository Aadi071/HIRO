"""The agent orchestration loop — the heart of the project.

This is the tool-use handshake (Topic 1) wrapped in a bounded loop (Topic 2):

    propose  -> the model emits tool calls
    execute  -> we run them
    feed back -> we return the results as the next turn
    repeat   -> the model reconsiders, until it produces a final answer

It speaks the OpenAI chat-completions protocol, so it works unchanged against
Ollama (local), Groq, Gemini, or OpenAI — only the endpoint/model differ.

Termination is OUR responsibility, not the model's: the loop runs at most
MAX_ITERATIONS times, so it always ends even if the model never stops calling
tools.
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

from openai import APIConnectionError, RateLimitError

from . import config
from .memory.reflection import build_lesson
from .memory.store import get_memory
from .memory.summarizer import compact_messages, summarize_history
from .model_router import ModelRouter
from .tools import registry

SYSTEM_PROMPT = (
    "You are a helpful assistant with access to tools. "
    "Answer directly in plain text when you already know the answer or can derive "
    "it from what you remember — do not call a tool, and never use run_python just "
    "to print text you could say yourself. Use tools only when they are actually "
    "needed to fetch information or compute a result. "
    "For any exact arithmetic, use the calculator tool rather than doing it in your head."
)


class Agent:
    def __init__(self, on_event: Optional[Callable[[str, str], None]] = None):
        """
        on_event(kind, text): optional callback for observing the loop. kind is
        one of 'tool_call', 'tool_result', 'assistant_text', 'stop', 'memory'.
        The CLI uses it to print what the agent is doing.
        """
        self.router = ModelRouter()
        self.on_event = on_event or (lambda kind, text: None)
        # None if the DB is unavailable — the agent then runs without memory.
        self.memory = get_memory()

    def run(self, user_goal: str, user_id: str = config.DEFAULT_USER_ID) -> str:
        """Single-turn entry point (used by the CLI).

        `user_id` scopes long-term memory to one tenant; the CLI uses the default
        local user, while the API passes the authenticated user's id.
        """
        messages = [
            {"role": "system", "content": self._system_prompt(user_goal, user_id)},
            {"role": "user", "content": user_goal},
        ]
        return self._run_loop(messages, user_goal, user_id)

    def run_chat(self, history: list[dict], user_id: str) -> str:
        """Multi-turn entry point (used by the worker).

        `history` is the prior conversation as a list of {role, content} messages,
        ending with the user's newest message. We prepend a fresh system prompt
        (with memory retrieved for the latest user turn) and continue the loop.
        """
        goal_text = ""
        for m in reversed(history):
            if m.get("role") == "user":
                goal_text = m.get("content", "")
                break
        system = {"role": "system", "content": self._system_prompt(goal_text, user_id)}
        messages = [system, *history]
        return self._run_loop(messages, goal_text, user_id)

    def _run_loop(self, messages: list[dict], goal_text: str, user_id: str) -> str:
        """The shared propose→execute→feed-back loop over a prepared message list."""
        for _ in range(config.MAX_ITERATIONS):
            messages = self._maybe_compact(messages)
            response = self._complete_with_backoff(messages)
            message = response.choices[0].message

            # Surface any text the model produced this turn.
            if message.content and message.content.strip():
                self.on_event("assistant_text", message.content)

            # 1. Record the assistant turn (including its tool calls) before we
            #    add any tool results — the protocol requires this ordering.
            messages.append(self._assistant_dict(message))

            # 2. No tool calls => the model is done.
            if not message.tool_calls:
                answer = (message.content or "").strip() or "(no text response)"
                self._remember(goal_text, answer, user_id)
                return answer

            # 3. Execute every tool the model requested this turn.
            #    Announce all calls first (stable order in the reasoning trace),
            #    then run them — concurrently when there's more than one and it's
            #    enabled, since independent tool calls needn't wait on each other.
            plan = []
            for call in message.tool_calls:
                name = call.function.name
                args = self._parse_args(call.function.arguments)
                self.on_event("tool_call", f"{name}({args})")
                plan.append((call, name, args))

            run = lambda p: registry.dispatch(p[1], p[2], user_id)
            if config.PARALLEL_TOOLS and len(plan) > 1:
                workers = min(len(plan), config.PARALLEL_TOOLS_MAX)
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    outputs = list(pool.map(run, plan))
            else:
                outputs = [run(p) for p in plan]

            # 4. Feed results back in call order, each tied to its call id.
            for (call, _n, _a), output in zip(plan, outputs):
                self.on_event("tool_result", output)
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": output}
                )

        # Hit the iteration cap without the model finishing — fail gracefully,
        # and reflect on the failure so we can do better next time.
        self.on_event("stop", "hit iteration limit")
        self._reflect_on_failure(
            goal_text,
            f"The agent could not finish within {config.MAX_ITERATIONS} steps.",
            user_id,
        )
        return (
            "I couldn't finish within the allowed number of steps "
            f"({config.MAX_ITERATIONS}). Try narrowing the request."
        )

    def _reflect_on_failure(self, goal: str, outcome: str, user_id: str) -> None:
        """Turn a failed task into a stored lesson (best-effort, never raises)."""
        if not self.memory or not goal:
            return
        try:
            client, model = self.router.for_task("heavy")
            lesson = build_lesson(client, model, goal, outcome)
            if lesson and self.memory.store_lesson(lesson, user_id):
                self.on_event("memory", "learned a lesson from this failure")
        except Exception:
            pass

    def _system_prompt(self, user_goal: str, user_id: str) -> str:
        """Base prompt + recalled facts (semantic) and lessons (procedural)."""
        if not self.memory:
            return SYSTEM_PROMPT
        try:
            facts = self.memory.retrieve(user_goal, user_id, tier="semantic")
        except Exception:
            facts = []
        try:
            lessons = self.memory.retrieve(user_goal, user_id, tier="procedural")
        except Exception:
            lessons = []

        prompt = SYSTEM_PROMPT
        if facts:
            self.on_event("memory", f"recalled {len(facts)} fact(s)")
            joined = "\n".join(f"- {m}" for m in facts)
            prompt += f"\n\nRelevant things you remember about the user:\n{joined}"
        if lessons:
            self.on_event("memory", f"recalled {len(lessons)} lesson(s) from past mistakes")
            joined = "\n".join(f"- {m}" for m in lessons)
            prompt += (
                f"\n\nLessons you have learned from past mistakes — follow them:\n{joined}"
            )

        # Corpus callosum: also surface memories connected via the concept graph
        # (associative recall), not just vector-similar ones.
        try:
            related = self.memory.related_memories(user_id, user_goal)
        except Exception:
            related = []
        # Avoid repeating anything already recalled above.
        seen = set(facts) | set(lessons)
        related = [r for r in related if r not in seen]
        if related:
            self.on_event("memory", f"associatively recalled {len(related)} related item(s)")
            joined = "\n".join(f"- {m}" for m in related)
            prompt += f"\n\nRelated things that may be relevant:\n{joined}"
        return prompt

    def _remember(self, user_goal: str, answer: str, user_id: str) -> None:
        """Extract and store durable facts from the finished task (best-effort)."""
        if not self.memory:
            return
        heavy_client, heavy_model = self.router.for_task("heavy")
        facts = self.memory.remember_from_task(
            user_goal, answer, user_id, heavy_client, heavy_model
        )
        if facts:
            self.on_event("memory", f"stored {len(facts)} new memory(ies)")
        # Also record the raw event (episodic) — fuel for later consolidation.
        try:
            self.memory.store_episode(user_goal, answer, user_id)
        except Exception:
            pass

    def _maybe_compact(self, messages: list[dict]) -> list[dict]:
        """Summarize old turns if the history has grown too long for the window."""
        heavy_client, heavy_model = self.router.for_task("heavy")
        new_messages, did = compact_messages(
            messages,
            lambda middle: summarize_history(heavy_client, heavy_model, middle),
            config.CONTEXT_COMPACT_THRESHOLD,
            config.CONTEXT_KEEP_RECENT,
        )
        if did:
            self.on_event("memory", "summarized earlier steps to fit the context window")
        return new_messages

    def _complete_with_backoff(self, messages):
        """Call the model, retrying transient errors with exponential backoff.

        Rate limits and brief network blips are transient — waiting 1s, 2s, 4s…
        and retrying is far better than crashing. A persistent failure (e.g. the
        server is down) still raises after the last attempt, and the CLI reports
        it cleanly. This is the transient-error companion to the circuit breaker,
        which handles a persistently-failing *tool*.
        """
        chat_client, chat_model = self.router.for_task("chat")
        # Keep the local model resident between turns — Ollama-only, since hosted
        # providers reject the unknown field.
        extra = {"keep_alive": config.OLLAMA_KEEP_ALIVE} if config.IS_OLLAMA else {}
        last_error = None
        for attempt in range(config.LLM_MAX_RETRIES):
            try:
                return chat_client.chat.completions.create(
                    model=chat_model,
                    max_tokens=config.MAX_TOKENS,
                    tools=registry.TOOLS,
                    messages=messages,
                    extra_body=extra,
                )
            except (RateLimitError, APIConnectionError) as e:
                last_error = e
                if attempt < config.LLM_MAX_RETRIES - 1:
                    wait = 2 ** attempt  # 1s, 2s, 4s, ...
                    self.on_event("stop", f"transient API error, retrying in {wait}s")
                    time.sleep(wait)
        raise last_error

    @staticmethod
    def _assistant_dict(message) -> dict:
        """Convert an assistant message (with optional tool calls) to a plain dict."""
        out = {"role": "assistant", "content": message.content or ""}
        if message.tool_calls:
            out["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in message.tool_calls
            ]
        return out

    @staticmethod
    def _parse_args(raw: str) -> dict:
        """Tool-call arguments arrive as a JSON string; parse them defensively."""
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            # Hand the model back an empty dict; dispatch will report the missing
            # argument, and the model can retry with valid JSON.
            return {}

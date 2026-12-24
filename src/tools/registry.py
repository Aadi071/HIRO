"""The tool registry: schemas the model sees, and the dispatch that runs them.

Two things live here, deliberately together:
  1. TOOLS  — the JSON-Schema definitions sent to the model in OpenAI
     "function" format. The model chooses tools *entirely* from these names +
     descriptions, so treat the descriptions as prompt engineering.
  2. dispatch() — maps a tool name to the Python function that implements it.

Adding a tool means: write the function, add a schema entry, add a line to
_IMPLS. The agent loop never changes.

The web_search tool is only registered if a TAVILY_API_KEY is configured, so the
agent runs fine without one.
"""
import json
import time
from collections import OrderedDict
from typing import Any

from .. import config
from ..knowledge.search import search as knowledge_search
from ..resilience.circuit_breaker import CircuitBreaker
from .calculator import calculate
from .code_exec import docker_available, run_python
from .web_search import web_search

# --- 1. Schemas the model sees (OpenAI function-calling format) ---
_CALCULATOR_TOOL = {
    "type": "function",
    "function": {
        "name": "calculator",
        "description": (
            "Evaluate an arithmetic expression and return the numeric result. "
            "Use this whenever the user needs exact arithmetic — addition, "
            "subtraction, multiplication, division, powers, or modulo. "
            "Do NOT do multi-digit math in your head; call this tool instead. "
            "Supports +, -, *, /, //, %, ** and parentheses. "
            "Example input: '(847 * 231) + 1000'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "The arithmetic expression to evaluate, e.g. '2 ** 10 / 4'.",
                }
            },
            "required": ["expression"],
        },
    },
}

_WEB_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": (
            "Search the web for current, real-world, or recent information. "
            "Use this when the answer depends on facts you may not know or that "
            "change over time — news, prices, weather, recent events, documentation, "
            "or anything after your training cutoff. Do NOT use it for arithmetic or "
            "for things you already know with confidence. The query should be a "
            "concise search phrase, not a full sentence."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "A concise web search query, e.g. 'top Hacker News story today'.",
                }
            },
            "required": ["query"],
        },
    },
}

_CODE_EXEC_TOOL = {
    "type": "function",
    "function": {
        "name": "run_python",
        "description": (
            "Execute a Python 3 snippet in a secure sandbox and return whatever it "
            "prints to stdout. Use this for computation, data manipulation, string "
            "processing, or anything easier to compute than to reason about. "
            "IMPORTANT: the sandbox has NO network access and NO state persists "
            "between calls, so each snippet must be self-contained. You MUST print() "
            "any result you want to see — the return value alone is not captured."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Self-contained Python 3 source. Must print() its results.",
                }
            },
            "required": ["code"],
        },
    },
}

_KNOWLEDGE_TOOL = {
    "type": "function",
    "function": {
        "name": "knowledge_search",
        "description": (
            "Search the user's uploaded knowledge base (their documents) for relevant "
            "passages. Use this when the question is about the user's own documents, "
            "projects, notes, policies, or any material they've provided — prefer it over "
            "web_search for anything that might be in their knowledge base. Returns cited "
            "passages; ground your answer in them and cite the sources."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "What to look up in the user's documents.",
                }
            },
            "required": ["query"],
        },
    },
}

# Build the active tool list. Optional tools only appear when usable, so the
# model is never offered a tool that can't run.
TOOLS: list[dict[str, Any]] = [_CALCULATOR_TOOL, _KNOWLEDGE_TOOL]
if config.TAVILY_API_KEY:
    TOOLS.append(_WEB_SEARCH_TOOL)
if docker_available():
    TOOLS.append(_CODE_EXEC_TOOL)

# --- 2. name -> implementation ---
# Impls take (args, user_id); most ignore user_id, knowledge_search uses it to
# scope retrieval to the caller's collections.
_IMPLS = {
    "calculator": lambda args, uid: calculate(args["expression"]),
    "web_search": lambda args, uid: web_search(args["query"]),
    "run_python": lambda args, uid: run_python(args["code"]),
    "knowledge_search": lambda args, uid: knowledge_search(args["query"], uid),
}

# One circuit breaker per tool, so a single flaky tool gets disabled without
# affecting the others.
_BREAKERS = {
    name: CircuitBreaker(
        name,
        threshold=config.CB_FAILURE_THRESHOLD,
        cooldown=config.CB_COOLDOWN_SECONDS,
    )
    for name in _IMPLS
}

# --- Tool-result cache -------------------------------------------------------
# Only read-style tools are cached: identical queries within the TTL are common
# in an agent loop (the model re-searches the same phrase) and each one costs a
# network round-trip (web_search) or an embed + vector query (knowledge_search).
# calculator/run_python are cheap or may be time-dependent, so they're not cached.
_CACHEABLE = {"web_search", "knowledge_search"}
# key -> (expires_at, result); OrderedDict gives us cheap FIFO eviction.
_CACHE: "OrderedDict[str, tuple[float, str]]" = OrderedDict()


def _cache_key(name: str, args: dict[str, Any], user_id: str | None) -> str:
    # user_id is part of the key so knowledge_search results never leak across tenants.
    return json.dumps([name, user_id, args], sort_keys=True, default=str)


def _cache_get(key: str) -> str | None:
    hit = _CACHE.get(key)
    if hit is None:
        return None
    expires_at, value = hit
    if time.monotonic() >= expires_at:
        _CACHE.pop(key, None)  # expired
        return None
    _CACHE.move_to_end(key)  # mark as recently used
    return value


def _cache_put(key: str, value: str) -> None:
    _CACHE[key] = (time.monotonic() + config.TOOL_CACHE_TTL_SEC, value)
    _CACHE.move_to_end(key)
    while len(_CACHE) > config.TOOL_CACHE_MAX:
        _CACHE.popitem(last=False)  # evict oldest


def clear_cache() -> None:
    """Drop all cached tool results (used by tests and after ingesting new docs)."""
    _CACHE.clear()


def dispatch(name: str, args: dict[str, Any], user_id: str | None = None) -> str:
    """Run the named tool with the given arguments, returning a string result.

    `user_id` scopes user-specific tools (knowledge_search); other tools ignore it.

    Wrapped in a per-tool circuit breaker: after repeated failures the breaker
    opens and we stop calling the tool, returning a 'disabled' message instead.

    Never raises: unknown tools and tool exceptions come back as error strings,
    because the agent loop feeds this straight to the model as a tool result and
    the model can often recover (retry, or pick a different tool).
    """
    impl = _IMPLS.get(name)
    if impl is None:
        return f"Error: unknown tool '{name}'"

    # Cache lookup (read-style tools only) — a hit skips the breaker and the call.
    cached = config.TOOL_CACHE_ENABLED and name in _CACHEABLE
    key = _cache_key(name, args, user_id) if cached else ""
    if cached:
        prior = _cache_get(key)
        if prior is not None:
            return prior

    breaker = _BREAKERS[name]
    if not breaker.allow():
        # Breaker is open and still cooling down — don't even call the tool.
        return breaker.disabled_message()

    try:
        result = impl(args, user_id)
    except KeyError as e:
        result = f"Error: missing required argument {e} for tool '{name}'"
    except Exception as e:
        result = f"Error: tool '{name}' failed: {e}"

    # Our tools signal failure by returning an "Error: ..." string rather than
    # raising, so that's what the breaker watches for.
    if result.startswith("Error:"):
        breaker.record_failure()
    else:
        breaker.record_success()
        if cached:  # only cache successful results
            _cache_put(key, result)
    return result

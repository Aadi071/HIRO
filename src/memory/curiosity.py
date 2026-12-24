"""Curiosity engine — HIRO teaches itself.

A learning cycle:
  1. propose_topics  — pick topics worth a deep dive, grounded in what the user
     cares about (from memory) plus a few novel/curious ones.
  2. deep_dive       — for each topic, produce a structured understanding:
     what it MEANS, how it WORKS, and what it ENABLES, plus standalone facts.
  3. store           — file the facts as (lower-weighted) semantic memories with
     analogies, and wire the concepts into the concept graph.

Run on a schedule (daily) and HIRO grows on its own. Self-learned facts get lower
importance than what the user explicitly teaches, so curated knowledge wins on recall.
"""
import json
import time

from .. import config
from .imaginal import encode_narrative, extract_triples

_HARVEST_SYSTEM = (
    "From this exchange, list up to 3 specific topics HIRO should study more deeply later "
    "to be more helpful — things it seemed fuzzy on, or that clearly matter to the user. "
    "Keep each 2-6 words. Reply ONLY as a JSON array of strings; use [] if nothing stands out."
)

IDLE_LAST_KEY = "hiro:idle:last"
FRONTIER_LAST_KEY = "hiro:frontier:last"
FRONTIER_IDX_KEY = "hiro:frontier:idx"
FRONTIER_ZERO_KEY = "hiro:frontier:zerostreak"  # learning-progress signal

_FRONTIER_SYSTEM = (
    "You are HIRO's intrinsic curiosity. Based ONLY on what you already know (below), name the "
    "SINGLE most valuable NEW topic to study next to deepen or connect your understanding — "
    "prefer something you only shallowly know, or that would bridge a gap between things you know. "
    "Reply with just the topic (2-6 words), nothing else."
)

_TOPICS_SYSTEM = (
    "You are HIRO's curiosity module. Given a summary of what the user cares about, propose "
    "{n} specific, substantive topics worth a deep technical dive to make you more useful. "
    "Mix a few adjacent to what's known with a few genuinely novel/curious ones. Keep each "
    "topic short (2-6 words). Reply ONLY as a JSON array of strings."
)

_DIVE_SYSTEM = (
    "You are HIRO doing a focused study of one topic. Explain it in three parts — what it "
    "MEANS, how it WORKS, and what it ENABLES (capabilities). Then distill 5 concise, "
    "standalone facts a knowledgeable person should retain. "
    'Reply ONLY as JSON: {"meaning":"...","mechanism":"...","capabilities":"...","facts":["...", ...]}. '
    "Each fact must stand on its own (name the topic in it)."
)


def _parse_list(raw: str) -> list[str]:
    a, b = raw.find("["), raw.rfind("]")
    if a == -1 or b == -1 or b < a:
        return []
    try:
        data = json.loads(raw[a : b + 1])
    except json.JSONDecodeError:
        return []
    return [str(x).strip() for x in data if isinstance(x, str) and x.strip()]


def _parse_dive(raw: str) -> dict:
    a, b = raw.find("{"), raw.rfind("}")
    if a == -1 or b == -1 or b < a:
        return {}
    try:
        d = json.loads(raw[a : b + 1])
    except json.JSONDecodeError:
        return {}
    facts = [str(x).strip() for x in d.get("facts", []) if isinstance(x, str) and x.strip()]
    return {
        "meaning": str(d.get("meaning", "")).strip(),
        "mechanism": str(d.get("mechanism", "")).strip(),
        "capabilities": str(d.get("capabilities", "")).strip(),
        "facts": facts,
    }


def propose_topics(client, model: str, context: str, n: int) -> list[str]:
    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=300,
            messages=[
                {"role": "system", "content": _TOPICS_SYSTEM.format(n=n)},
                {"role": "user", "content": context or "The user's interests are not yet known."},
            ],
        )
        return _parse_list((resp.choices[0].message.content or "").strip())[:n]
    except Exception:
        return []


def deep_dive(client, model: str, topic: str, search_fn=None) -> dict:
    grounding = ""
    if search_fn is not None:
        try:
            found = search_fn(topic)
            if found and not found.startswith("Error"):
                grounding = f"\n\nReference material:\n{found[:1500]}"
        except Exception:
            pass
    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=700,
            messages=[
                {"role": "system", "content": _DIVE_SYSTEM},
                {"role": "user", "content": f"Topic: {topic}{grounding}"},
            ],
        )
        return _parse_dive((resp.choices[0].message.content or "").strip())
    except Exception:
        return {}


def harvest_interests(client, model: str, user_goal: str, answer: str) -> list[str]:
    """After a chat, extract topics worth studying later (fuel for self-propelled curiosity)."""
    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=120,
            messages=[
                {"role": "system", "content": _HARVEST_SYSTEM},
                {"role": "user", "content": f"User: {user_goal}\nAssistant: {answer}"},
            ],
        )
        return _parse_list((resp.choices[0].message.content or "").strip())[:3]
    except Exception:
        return []


def pick_frontier_topic(client, model: str, memory, user_id: str) -> str | None:
    """Generate HIRO's own next topic from its knowledge frontier (intrinsic curiosity).

    Looks at the least-connected concepts in its graph plus a few known facts, and
    asks itself what would most deepen or bridge its understanding. Cold-start (no
    knowledge yet) falls back to a broad seed topic.
    """
    try:
        edges = memory.all_edges(user_id, limit=200)
    except Exception:
        edges = []
    degree: dict[str, int] = {}
    for src, _rel, dst, _w in edges:
        degree[src] = degree.get(src, 0) + 1
        degree[dst] = degree.get(dst, 0) + 1
    shallow = sorted(degree, key=lambda k: degree[k])[:12]  # least-connected = frontier
    try:
        facts = [f["content"] for f in memory.list_by_tier(user_id, "semantic", limit=8)]
    except Exception:
        facts = []

    if not shallow and not facts:
        seeds = propose_topics(client, model, "", 1)  # cold start: broad seed
        return seeds[0] if seeds else None

    context = (
        f"Concepts I only shallowly know: {', '.join(shallow) or '(none yet)'}.\n"
        f"Some things I know: {'; '.join(facts) or '(none yet)'}"
    )
    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=40,
            messages=[
                {"role": "system", "content": _FRONTIER_SYSTEM},
                {"role": "user", "content": context},
            ],
        )
        topic = (resp.choices[0].message.content or "").strip().strip('"').splitlines()[0].strip()
        return topic or None
    except Exception:
        return None


def _study(user_id: str, topics: list[str]) -> dict | None:
    """Lazily build model + memory and run a 1-topic learn cycle. Safe if DB is down."""
    from .store import get_memory
    from ..model_router import ModelRouter

    mem = get_memory()
    if mem is None:
        return None
    client, model = ModelRouter().for_task("heavy")
    search_fn = None
    if config.TAVILY_API_KEY:
        from ..tools.web_search import web_search

        search_fn = web_search
    res = learn_cycle(user_id, client, model, mem, n=len(topics), topics=topics, search_fn=search_fn)
    return {"user_id": user_id, "topic": topics[0], "facts": res["facts"]}


def _rotate_user(r) -> str | None:
    """Pick one user to frontier-study this tick (round-robin across all users)."""
    from ..scheduler import _all_user_ids

    try:
        ids = _all_user_ids()
    except Exception:
        ids = []
    if not ids:
        return None
    idx = r.incr(FRONTIER_IDX_KEY) - 1
    return ids[idx % len(ids)]


def maybe_idle_learn(r, now: float | None = None) -> dict | None:
    """Self-propelled learning during idle time — two intrinsic drives, budgeted.

    1) Reactive: drain the curiosity queue (topics harvested from recent chats).
    2) Intrinsic: if the queue is empty, probe the knowledge frontier — a topic HIRO
       generates from its OWN graph gaps — so it keeps learning with zero user input.
    Each drive has its own rhythm, so it stays a background trickle.
    """
    if not config.IDLE_LEARN:
        return None
    from .. import bus

    now = now or time.time()

    # 1) Reactive: recent-encounter queue (faster cadence).
    if now - float(r.get(IDLE_LAST_KEY) or 0) >= config.IDLE_LEARN_INTERVAL_SEC:
        item = bus.pop_interest(r)
        if item is not None:
            r.set(IDLE_LAST_KEY, now)
            out = _study(item["user_id"], [item["topic"]])
            if out:
                out["source"] = "queue"
            return out

    # 2) Intrinsic: knowledge-frontier self-study (slower cadence, no user needed).
    if config.IDLE_FRONTIER and now - float(r.get(FRONTIER_LAST_KEY) or 0) >= config.IDLE_FRONTIER_INTERVAL_SEC:
        uid = _rotate_user(r)
        if uid is None:
            return None
        r.set(FRONTIER_LAST_KEY, now)
        from .store import get_memory
        from ..model_router import ModelRouter

        mem = get_memory()
        if mem is None:
            return None
        client, model = ModelRouter().for_task("heavy")
        # Learning-progress steering: if recent frontier studies stopped yielding new
        # facts (region exhausted), explore something NOVEL instead of the same gaps.
        zero_streak = int(r.get(FRONTIER_ZERO_KEY) or 0)
        if zero_streak >= 3:
            seeds = propose_topics(client, model, "", 1)  # jump to a novel area
            topic = seeds[0] if seeds else None
            r.set(FRONTIER_ZERO_KEY, 0)
        else:
            topic = pick_frontier_topic(client, model, mem, uid)
        if not topic:
            return None
        out = _study(uid, [topic])
        if out:
            out["source"] = "frontier"
            # Track whether we're making progress (gaining new facts) or stalling.
            if out.get("facts", 0) > 0:
                r.set(FRONTIER_ZERO_KEY, 0)
            else:
                r.incr(FRONTIER_ZERO_KEY)
        return out

    return None


def _context_from_memory(memory, user_id: str) -> str:
    try:
        facts = memory.list_by_tier(user_id, "semantic", limit=15)
        return "The user cares about: " + "; ".join(f["content"] for f in facts)
    except Exception:
        return ""


def learn_cycle(user_id, client, model, memory, n=None, topics=None, search_fn=None) -> dict:
    """Run one self-learning cycle. Returns {topics:[...], facts:n_stored}."""
    n = n or config.LEARN_TOPICS_PER_CYCLE
    if not topics:
        topics = propose_topics(client, model, _context_from_memory(memory, user_id), n)
    if not topics:
        return {"topics": [], "facts": 0}

    total = 0
    learned_topics = []
    for topic in topics:
        dive = deep_dive(client, model, topic, search_fn)
        facts = dive.get("facts", [])
        if not facts:
            continue
        for fact in facts:
            narrative = encode_narrative(client, model, fact) if config.ENABLE_NARRATIVE else None
            if memory.write(
                fact, user_id, tier="semantic", importance=config.SELF_LEARN_IMPORTANCE,
                narrative=narrative, source="self_learn", confidence=0.5,
            ):
                total += 1
        try:
            triples = extract_triples(client, model, f"{topic}: " + " ".join(facts))
            if triples:
                memory.add_edges(user_id, triples)
        except Exception:
            pass
        learned_topics.append(topic)

    return {"topics": learned_topics, "facts": total}

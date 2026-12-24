"""Memory consolidation — HIRO's "sleep" pass.

Periodically reviews recent EPISODIC memories (raw events) and distills them into
durable SEMANTIC facts and PROCEDURAL lessons, then gently decays what hasn't been
recalled lately. This is what keeps memory maturing (events -> facts -> skills) and
lean, instead of hoarding transcripts — mirroring how sleep consolidates the day.

Run it per user on a schedule (or via a worker job). `consolidate` is best-effort
and never raises.
"""
import json
import time

from .. import config
from .imaginal import encode_narrative, extract_triples

CONSOLIDATE_LAST_KEY = "hiro:consol:last"
CONSOLIDATE_IDX_KEY = "hiro:consol:idx"

_CONSOLIDATE_SYSTEM = (
    "You are HIRO's memory-consolidation module. You are given a list of recent raw "
    "events (episodic memories) about one user. Distill them into durable knowledge:\n"
    "- FACTS: lasting facts about the user or their work (preferences, goals, names).\n"
    "- LESSONS: general guidance for handling similar tasks better next time.\n"
    "Merge duplicates, keep each item short, and only include genuinely durable items. "
    'Respond ONLY as JSON: {"facts": ["..."], "lessons": ["..."]}. Use empty arrays if none.'
)


def _parse(raw: str) -> tuple[list[str], list[str]]:
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1 or end < start:
        return [], []
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return [], []
    facts = [str(x).strip() for x in data.get("facts", []) if isinstance(x, str) and x.strip()]
    lessons = [str(x).strip() for x in data.get("lessons", []) if isinstance(x, str) and x.strip()]
    return facts, lessons


def consolidate(user_id: str, client, model: str, memory, limit: int = 30) -> dict:
    """Distill recent episodes into facts + lessons, then decay stale memories.

    Returns {"facts": n_stored, "lessons": n_stored}. Dedup in write() means
    re-running is safe and won't pile up duplicates.
    """
    try:
        episodes = memory.recent_episodes(user_id, limit)
    except Exception:
        return {"facts": 0, "lessons": 0}
    if not episodes:
        return {"facts": 0, "lessons": 0}

    try:
        resp = client.chat.completions.create(
            model=model,
            max_tokens=512,
            messages=[
                {"role": "system", "content": _CONSOLIDATE_SYSTEM},
                {"role": "user", "content": "\n".join(f"- {e}" for e in episodes)},
            ],
        )
        facts, lessons = _parse((resp.choices[0].message.content or "").strip())
    except Exception:
        facts, lessons = [], []

    # Store facts with a dual-coded narrative (analogy) when enabled.
    n_facts = 0
    for f in facts:
        narrative = encode_narrative(client, model, f) if config.ENABLE_NARRATIVE else None
        if memory.write(
            f, user_id, tier="semantic", narrative=narrative, source="consolidation", confidence=0.7
        ):
            n_facts += 1
    n_lessons = sum(1 for les in lessons if memory.store_lesson(les, user_id, source="consolidation"))

    # Build the concept graph from the episodes (associative recall).
    edges = 0
    try:
        triples = extract_triples(client, model, "\n".join(episodes))
        if triples:
            edges = memory.add_edges(user_id, triples)
    except Exception:
        pass

    # Soft forgetting: fade importance of memories not recalled recently.
    try:
        memory.decay(user_id)
    except Exception:
        pass

    # Hard forgetting (bounded storage): cap episodes and delete faded, low-value,
    # self-learned memories — keeping user-taught facts and lessons.
    pruned = 0
    try:
        pruned += memory.prune_episodes(user_id, config.EPISODE_RETENTION)
        pruned += memory.forget(
            user_id, config.FORGET_IMPORTANCE_FLOOR, config.FORGET_UNUSED_DAYS
        )
    except Exception:
        pass

    return {"facts": n_facts, "lessons": n_lessons, "edges": edges, "pruned": pruned}


def maybe_consolidate(r, now: float | None = None) -> dict | None:
    """Self-triggering 'sleep' pass during idle time — no user/script needed.

    Budgeted and round-robin across users; only consolidates a user who has gained
    new episodes since last time (so it isn't busy-work). Returns a summary or None.
    """
    if not config.CONSOLIDATE_AUTO:
        return None
    now = now or time.time()
    if now - float(r.get(CONSOLIDATE_LAST_KEY) or 0) < config.CONSOLIDATE_INTERVAL_SEC:
        return None

    from ..scheduler import _all_user_ids

    try:
        ids = _all_user_ids()
    except Exception:
        ids = []
    if not ids:
        return None
    r.set(CONSOLIDATE_LAST_KEY, now)
    uid = ids[(r.incr(CONSOLIDATE_IDX_KEY) - 1) % len(ids)]

    from .store import get_memory

    mem = get_memory()
    if mem is None:
        return None
    try:
        episodic = mem.tier_counts(uid).get("episodic", 0)
    except Exception:
        return None
    seen_key = f"hiro:consol:count:{uid}"
    if episodic <= int(r.get(seen_key) or 0):
        return None  # no new experience to consolidate for this user

    from ..model_router import ModelRouter

    client, model = ModelRouter().for_task("heavy")
    result = consolidate(uid, client, model, mem)
    r.set(seen_key, episodic)
    return {"user_id": uid, **result}

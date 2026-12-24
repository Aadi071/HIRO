"""Long-term memory: embed text, store it, and retrieve the most relevant pieces.

The write path:  text ──embed──► vector ──► INSERT into agent_memory
The read path:   query ──embed──► vector ──► nearest neighbours by cosine distance

Embeddings come from Ollama (the same local server as the LLM), so memory is free
and offline. Retrieval uses pgvector's `<=>` cosine-distance operator and a
distance threshold, so genuinely-irrelevant memories are not injected.

`get_memory()` returns a ready Memory instance, or None if the database can't be
reached — the agent then simply runs without long-term memory.
"""
import json
import re
from typing import Optional

from openai import OpenAI

from .. import config
from . import db

_EXTRACT_PROMPT = (
    "From the following exchange, extract any DURABLE facts worth remembering "
    "long-term about the user or their project — names, preferences, goals, "
    "decisions, key details. Ignore one-off questions and small talk. "
    "Respond ONLY with a JSON array of short factual strings, e.g. "
    '["The user is named Anty", "The user is building a job queue in Go"]. '
    "If there is nothing durable, respond with []."
)


def _to_vector_literal(vec: list[float]) -> str:
    """Format a float list as a pgvector text literal, e.g. '[0.1,0.2,0.3]'."""
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


def _bfs_entities(edges: list[tuple], terms: list[str], hops: int) -> set:
    """Breadth-first walk of the concept graph from term-matched seeds, up to `hops`.

    edges: list of (src, dst). terms: lowercased query terms. Returns the set of
    reachable entities (concepts) — the associative neighbourhood of the query.
    """
    adj: dict = {}
    for s, d in edges:
        adj.setdefault(s, set()).add(d)
        adj.setdefault(d, set()).add(s)  # graph is undirected for recall
    frontier = {e for e in adj if any(t in e.lower() for t in terms)}
    seen = set(frontier)
    for _ in range(max(0, hops)):
        nxt = set()
        for e in frontier:
            nxt |= adj.get(e, set())
        nxt -= seen
        if not nxt:
            break
        seen |= nxt
        frontier = nxt
    return seen


def _salience(distance: float, importance: float, age_seconds: float) -> float:
    """Blend relevance + recency + importance into one recall score (higher = better).

    - relevance: closer in cosine distance ranks higher (distance 0..2 -> 1..0)
    - recency:   exponential decay with a configurable half-life
    - importance: capped and normalised
    Modeled on the Generative-Agents memory score.
    """
    relevance = max(0.0, 1.0 - distance / 2.0)
    half_life = max(1e-6, config.MEMORY_RECENCY_HALFLIFE_DAYS * 86400.0)
    recency = 0.5 ** (max(0.0, age_seconds) / half_life)
    imp = min(max(importance, 0.0), 5.0) / 5.0
    return (
        config.MEMORY_W_RELEVANCE * relevance
        + config.MEMORY_W_RECENCY * recency
        + config.MEMORY_W_IMPORTANCE * imp
    )


class Memory:
    def __init__(self) -> None:
        # Reuse the OpenAI-compatible client to reach Ollama's embeddings endpoint.
        self._client = OpenAI(base_url=config.BASE_URL, api_key=config.API_KEY)

    def embed(self, text: str) -> list[float]:
        """Return the embedding vector for a piece of text."""
        resp = self._client.embeddings.create(model=config.EMBED_MODEL, input=text)
        return resp.data[0].embedding

    def write(
        self,
        content: str,
        user_id: str,
        tier: str = "semantic",
        importance: float = 1.0,
        narrative: str | None = None,
        source: str = "user",
        confidence: float = 1.0,
        diagram: str | None = None,
    ) -> bool:
        """Embed and store a memory for a user. Returns False if skipped as a duplicate.

        tier: 'episodic' (raw event) | 'semantic' (fact) | 'procedural' (lesson).
        source: provenance — user | conversation | reflection | consolidation | self_learn.
        confidence: how trusted (1.0 user-given → lower for self-learned web facts).
        diagram: optional Mermaid diagram (visual dual-coding).
        """
        content = content.strip()
        if not content:
            return False
        emb = self.embed(content)
        if self._is_duplicate(emb, user_id, tier):
            return False  # near-identical memory of this tier already stored
        vec = _to_vector_literal(emb)
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO agent_memory "
                "(user_id, content, embedding, tier, importance, narrative, source, confidence, diagram) "
                "VALUES (%s, %s, %s::vector, %s, %s, %s, %s, %s, %s)",
                (user_id, content, vec, tier, importance, narrative, source, confidence, diagram),
            )
            conn.commit()
        return True

    def nearest_fact(self, embedding: list[float], user_id: str) -> tuple[str, float] | None:
        """The single most similar existing semantic fact (for contradiction checks)."""
        vec = _to_vector_literal(embedding)
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT content, embedding <=> %s::vector AS d FROM agent_memory "
                "WHERE user_id = %s AND tier = 'semantic' ORDER BY d LIMIT 1",
                (vec, user_id),
            )
            row = cur.fetchone()
        return (row[0], float(row[1])) if row else None

    def list_for_review(self, user_id: str, limit: int = 100) -> list[dict]:
        """Facts/lessons with provenance — the learning journal (least-trusted first)."""
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id, content, tier, source, confidence, importance, uses, narrative "
                "FROM agent_memory WHERE user_id = %s AND tier IN ('semantic','procedural') "
                "ORDER BY (source = 'user') ASC, confidence ASC, created_at DESC LIMIT %s",
                (user_id, limit),
            )
            return [
                {
                    "id": mid, "content": c, "tier": tier, "source": src,
                    "confidence": float(conf), "importance": float(imp), "uses": int(u),
                    "narrative": narr,
                }
                for (mid, c, tier, src, conf, imp, u, narr) in cur.fetchall()
            ]

    def delete_memory(self, mem_id: int, user_id: str) -> bool:
        """Prune a memory the user rejects (only their own)."""
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM agent_memory WHERE id = %s AND user_id = %s", (mem_id, user_id)
            )
            deleted = cur.rowcount > 0
            conn.commit()
        return deleted

    # --- bounded memory (forgetting) ---
    def prune_episodes(self, user_id: str, keep: int) -> int:
        """Keep only the newest `keep` episodic memories for a user; delete older ones.

        Episodes are raw fuel for consolidation — once distilled they aren't needed,
        so this caps the fastest-growing tier. Returns rows deleted.
        """
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM agent_memory
                WHERE tier = 'episodic' AND user_id = %s AND id NOT IN (
                    SELECT id FROM agent_memory
                    WHERE tier = 'episodic' AND user_id = %s
                    ORDER BY created_at DESC LIMIT %s
                )
                """,
                (user_id, user_id, keep),
            )
            n = cur.rowcount
            conn.commit()
        return n

    def forget(self, user_id: str, floor: float, unused_days: float) -> int:
        """Delete faded, low-value memories — but never user-taught facts or lessons.

        A memory is forgotten only if it's below the importance floor AND hasn't been
        recalled in `unused_days`. Procedural lessons and anything you taught are
        exempt (hard-won knowledge shouldn't evaporate). Returns rows deleted.
        """
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM agent_memory
                WHERE user_id = %s
                  AND tier <> 'procedural'
                  AND source <> 'user'
                  AND importance < %s
                  AND COALESCE(last_used_at, created_at) < now() - (%s || ' days')::interval
                """,
                (user_id, floor, unused_days),
            )
            n = cur.rowcount
            conn.commit()
        return n

    # --- concept graph (associative recall) ---
    def add_edges(self, user_id: str, triples: list[list[str]]) -> int:
        """Add entity->relation->entity edges; repeats bump the edge weight."""
        added = 0
        with db.connect() as conn, conn.cursor() as cur:
            for s, r, o in triples:
                cur.execute(
                    "UPDATE concept_edges SET weight = weight + 1 "
                    "WHERE user_id = %s AND src = %s AND relation = %s AND dst = %s",
                    (user_id, s, r, o),
                )
                if cur.rowcount == 0:
                    cur.execute(
                        "INSERT INTO concept_edges (user_id, src, relation, dst) "
                        "VALUES (%s, %s, %s, %s)",
                        (user_id, s, r, o),
                    )
                    added += 1
            conn.commit()
        return added

    def related_memories(self, user_id: str, query: str, k: int = 2, hops: int = 2) -> list[str]:
        """Associative recall via multi-hop traversal of the concept graph.

        Seeds from query terms, then walks the graph up to `hops` edges out — so it
        surfaces memories connected through a chain of ideas, not just direct term
        matches (e.g. query 'job queue' -> Flowline -> Postgres -> SKIP LOCKED).
        """
        terms = list(dict.fromkeys(re.findall(r"[A-Za-z]{4,}", query.lower())))[:6]
        if not terms:
            return []
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT src, dst FROM concept_edges WHERE user_id = %s LIMIT 2000", (user_id,)
            )
            edges = cur.fetchall()
            entities = _bfs_entities(edges, terms, hops)
            if not entities:
                return []
            ents = list(entities)[:12]
            mlike = " OR ".join(["content ILIKE %s"] * len(ents))
            mparams: list = [user_id] + [f"%{e}%" for e in ents] + [k]
            cur.execute(
                f"SELECT content FROM agent_memory "
                f"WHERE user_id = %s AND tier IN ('semantic','procedural') AND ({mlike}) LIMIT %s",
                tuple(mparams),
            )
            return [r[0] for r in cur.fetchall()]

    def storage_stats(self, user_id: str) -> dict:
        """Rows and estimated size per tier — so bounded memory is visible."""
        dim_bytes = config.EMBED_DIM * 4  # ~4 bytes per float32 in the vector
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT tier, COUNT(*), COALESCE(SUM(length(content)),0) "
                "FROM agent_memory WHERE user_id = %s GROUP BY tier",
                (user_id,),
            )
            out = {}
            for tier, n, chars in cur.fetchall():
                out[tier] = {"rows": int(n), "kb": round((int(n) * dim_bytes + int(chars)) / 1024, 1)}
        return out

    def tier_counts(self, user_id: str) -> dict:
        """How many memories the user has in each tier."""
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT tier, COUNT(*) FROM agent_memory WHERE user_id = %s GROUP BY tier",
                (user_id,),
            )
            return {tier: n for (tier, n) in cur.fetchall()}

    def list_by_tier(self, user_id: str, tier: str, limit: int = 100) -> list[dict]:
        """Memories of one tier with their dual-coded narrative/diagram and salience."""
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT content, narrative, importance, uses, diagram FROM agent_memory "
                "WHERE user_id = %s AND tier = %s "
                "ORDER BY importance DESC, uses DESC, created_at DESC LIMIT %s",
                (user_id, tier, limit),
            )
            return [
                {"content": c, "narrative": n, "importance": float(imp), "uses": int(u), "diagram": dg}
                for (c, n, imp, u, dg) in cur.fetchall()
            ]

    def all_edges(self, user_id: str, limit: int = 100) -> list[tuple[str, str, str, float]]:
        """Return the user's concept-graph edges (for inspection)."""
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT src, relation, dst, weight FROM concept_edges "
                "WHERE user_id = %s ORDER BY weight DESC LIMIT %s",
                (user_id, limit),
            )
            return [(s, r, d, w) for (s, r, d, w) in cur.fetchall()]

    def store_lesson(self, lesson: str, user_id: str, source: str = "reflection") -> bool:
        """Store a reflective lesson (procedural memory) — lessons weigh a bit heavier."""
        return self.write(
            lesson, user_id, tier="procedural", importance=1.5, source=source, confidence=0.9
        )

    def store_episode(self, goal: str, answer: str, user_id: str) -> bool:
        """Store a raw event (episodic memory) — low importance, fuel for consolidation."""
        content = (
            f"On a past task the user asked: '{goal[:200]}'. "
            f"The assistant answered: '{answer[:200]}'."
        )
        return self.write(
            content, user_id, tier="episodic", importance=0.5, source="episode", confidence=0.6
        )

    def recent_episodes(self, user_id: str, limit: int = 30) -> list[str]:
        """Most recent episodic memories, newest first (input to consolidation)."""
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT content FROM agent_memory "
                "WHERE user_id = %s AND tier = 'episodic' ORDER BY created_at DESC LIMIT %s",
                (user_id, limit),
            )
            return [r[0] for r in cur.fetchall()]

    def decay(self, user_id: str, factor: float = 0.9) -> None:
        """Gently lower the importance of memories not recalled recently (forgetting).

        Salience-based soft forgetting: unused memories fade in the ranking over time
        without being deleted. Lessons are exempt — hard-won guidance shouldn't decay.
        """
        cutoff = config.MEMORY_RECENCY_HALFLIFE_DAYS
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE agent_memory
                SET importance = importance * %s
                WHERE user_id = %s
                  AND tier <> 'procedural'
                  AND COALESCE(last_used_at, created_at) < now() - (%s || ' days')::interval
                """,
                (factor, user_id, cutoff),
            )
            conn.commit()

    def _is_duplicate(self, embedding: list[float], user_id: str, tier: str) -> bool:
        """True if this user already has a same-tier memory within the dedup distance."""
        vec = _to_vector_literal(embedding)
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT embedding <=> %s::vector AS distance "
                "FROM agent_memory WHERE user_id = %s AND tier = %s ORDER BY distance LIMIT 1",
                (vec, user_id, tier),
            )
            row = cur.fetchone()
        return row is not None and row[0] <= config.MEMORY_DEDUP_DISTANCE

    def retrieve(
        self,
        query: str,
        user_id: str,
        k: Optional[int] = None,
        max_distance: Optional[float] = None,
        tier: Optional[str] = None,
    ) -> list[str]:
        """Return up to k of THIS user's memories most relevant to the query.

        Only memories within `max_distance` (cosine) are returned, so an unrelated
        query pulls back nothing rather than the least-irrelevant junk. Pass `tier`
        to restrict to 'semantic' facts or 'procedural' lessons.
        """
        k = k or config.MEMORY_TOP_K
        max_distance = config.MEMORY_MAX_DISTANCE if max_distance is None else max_distance
        pool = max(k * 4, config.MEMORY_CANDIDATE_POOL)
        vec = _to_vector_literal(self.embed(query))

        where = "WHERE user_id = %s"
        params: list = [vec, user_id]
        if tier is not None:
            where += " AND tier = %s"
            params.append(tier)
        params.append(pool)

        with db.connect() as conn, conn.cursor() as cur:
            # Pull a candidate pool by vector distance, then re-rank by salience.
            cur.execute(
                f"""
                SELECT id, content,
                       embedding <=> %s::vector AS distance,
                       importance,
                       EXTRACT(EPOCH FROM (now() - COALESCE(last_used_at, created_at))) AS age_s
                FROM agent_memory
                {where}
                ORDER BY distance
                LIMIT %s
                """,
                tuple(params),
            )
            rows = cur.fetchall()

            scored = [
                (mid, content, _salience(distance, importance, age_s))
                for (mid, content, distance, importance, age_s) in rows
                if distance <= max_distance
            ]
            scored.sort(key=lambda x: x[2], reverse=True)
            top = scored[:k]

            # Reinforce: the act of recalling a memory strengthens it.
            if top:
                cur.execute(
                    "UPDATE agent_memory SET uses = uses + 1, last_used_at = now() "
                    "WHERE id = ANY(%s)",
                    ([mid for mid, _, _ in top],),
                )
                conn.commit()

        return [content for _mid, content, _score in top]

    def remember_from_task(
        self, user_goal: str, answer: str, user_id: str, client=None, model: str = None
    ) -> list[str]:
        """Ask the model to extract durable facts from a finished task and store them.

        Extraction is a 'heavy' pass, so the caller passes the router's heavy
        client/model; if omitted, it falls back to the local embedding client/model.
        Best-effort: any error (bad JSON from a small model, embedding failure) is
        swallowed so remembering never breaks the agent. Returns the facts stored.
        """
        client = client or self._client
        model = model or config.MODEL
        try:
            resp = client.chat.completions.create(
                model=model,
                max_tokens=512,
                messages=[
                    {"role": "system", "content": _EXTRACT_PROMPT},
                    {"role": "user", "content": f"User: {user_goal}\nAssistant: {answer}"},
                ],
            )
            raw = (resp.choices[0].message.content or "").strip()
            facts = self._parse_facts(raw)
            # Only count facts actually stored (write() skips near-duplicates).
            stored = [
                fact
                for fact in facts
                if self.write(fact, user_id, source="conversation", confidence=0.8)
            ]
            return stored
        except Exception:
            return []

    @staticmethod
    def _parse_facts(raw: str) -> list[str]:
        """Pull a JSON array of strings out of a model reply, tolerating extra text."""
        start, end = raw.find("["), raw.rfind("]")
        if start == -1 or end == -1 or end < start:
            return []
        try:
            data = json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            return []
        return [str(x).strip() for x in data if isinstance(x, str) and x.strip()]


def get_memory() -> Optional[Memory]:
    """Initialise the store and return a Memory, or None if the DB is unavailable."""
    try:
        db.init_db()
        return Memory()
    except Exception as e:
        print(f"  (long-term memory disabled: {e})")
        return None

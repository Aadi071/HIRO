"""Retrieval for the knowledge_search tool.

Embeds the query, finds the nearest chunks *within collections the user may access*
(their own + shared), and returns them with a document-title citation so the agent
grounds its answer and cites sources rather than inventing.
"""
from openai import OpenAI

from .. import config
from . import db

_client = OpenAI(base_url=config.BASE_URL, api_key=config.API_KEY)


def _embed_literal(text: str) -> str:
    vec = _client.embeddings.create(model=config.EMBED_MODEL, input=text).data[0].embedding
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


def search(query: str, user_id: str, k: int | None = None) -> str:
    """Return a formatted, cited passage list for the agent (or a 'no results' note)."""
    k = k or config.KNOWLEDGE_TOP_K
    try:
        db.init_chunks()
        with db.connect() as conn, conn.cursor() as cur:
            # Collections this user can read: their own, plus any shared ones.
            cur.execute(
                "SELECT id FROM collections WHERE owner_id = %s OR shared = true",
                (user_id,),
            )
            allowed = [r[0] for r in cur.fetchall()]
            if not allowed:
                return "No knowledge collections available for this user."

            vec = _embed_literal(query)
            cur.execute(
                """
                SELECT c.content,
                       d.title,
                       c.embedding <=> %s::vector AS distance
                FROM knowledge_chunks c
                JOIN documents d ON d.id = c.document_id
                WHERE c.collection_id = ANY(%s)
                ORDER BY distance
                LIMIT %s
                """,
                (vec, allowed, k),
            )
            rows = cur.fetchall()
    except Exception as e:
        return f"Error: knowledge search failed: {e}"

    hits = [(content, title) for (content, title, dist) in rows if dist <= config.KNOWLEDGE_MAX_DISTANCE]
    if not hits:
        return "No relevant passages found in the knowledge base."

    lines = ["Relevant passages from the knowledge base (cite these):"]
    for i, (content, title) in enumerate(hits, 1):
        snippet = content.strip().replace("\n", " ")
        if len(snippet) > 400:
            snippet = snippet[:400] + "…"
        lines.append(f"[{i}] (source: {title}) {snippet}")
    return "\n".join(lines)

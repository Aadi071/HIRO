"""Database connection and schema for the long-term memory store.

We use plain psycopg (v3) and talk to pgvector through SQL. The schema is a
single table: the memory text, its embedding vector, and a timestamp. An HNSW
index makes nearest-neighbour search fast as the store grows.

All setup here is idempotent (IF NOT EXISTS), so init_db() is safe to call on
every startup.
"""
import psycopg

from .. import config


def connect() -> psycopg.Connection:
    """Open a connection. Raises if the DB is unreachable (caller decides what to do)."""
    return psycopg.connect(config.DATABASE_URL, connect_timeout=5)


def init_db() -> None:
    """Create the vector extension, memory table, and index if they don't exist."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        # The embedding dimension is baked into the column type, so it must match
        # the embedding model (config.EMBED_DIM).
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS agent_memory (
                id          BIGSERIAL PRIMARY KEY,
                user_id     UUID,
                content     TEXT NOT NULL,
                embedding   VECTOR({config.EMBED_DIM}) NOT NULL,
                created_at  TIMESTAMPTZ DEFAULT now()
            );
            """
        )
        # Multi-tenancy migration for pre-existing tables: add user_id if missing and
        # backfill NULLs to the default (CLI) user so old memories stay retrievable.
        cur.execute("ALTER TABLE agent_memory ADD COLUMN IF NOT EXISTS user_id UUID;")
        cur.execute(
            "UPDATE agent_memory SET user_id = %s WHERE user_id IS NULL;",
            (config.DEFAULT_USER_ID,),
        )
        # Memory tier: 'episodic' (raw events) | 'semantic' (facts) | 'procedural' (lessons).
        cur.execute(
            "ALTER TABLE agent_memory ADD COLUMN IF NOT EXISTS tier TEXT DEFAULT 'semantic';"
        )
        # Salience fields: importance, how often recalled, and when last recalled.
        cur.execute("ALTER TABLE agent_memory ADD COLUMN IF NOT EXISTS importance REAL DEFAULT 1.0;")
        cur.execute("ALTER TABLE agent_memory ADD COLUMN IF NOT EXISTS uses INT DEFAULT 0;")
        cur.execute("ALTER TABLE agent_memory ADD COLUMN IF NOT EXISTS last_used_at TIMESTAMPTZ;")
        # Dual-coding: an 'imaginal' encoding (analogy/story) alongside the verbal content.
        cur.execute("ALTER TABLE agent_memory ADD COLUMN IF NOT EXISTS narrative TEXT;")
        # Provenance + confidence: where a memory came from and how trusted it is,
        # so autonomous (self-learned) knowledge is reviewable and prunable.
        cur.execute("ALTER TABLE agent_memory ADD COLUMN IF NOT EXISTS source TEXT DEFAULT 'user';")
        cur.execute("ALTER TABLE agent_memory ADD COLUMN IF NOT EXISTS confidence REAL DEFAULT 1.0;")
        # Visual dual-coding: an auto-generated Mermaid diagram for a concept.
        cur.execute("ALTER TABLE agent_memory ADD COLUMN IF NOT EXISTS diagram TEXT;")
        # Concept graph: entity -> relation -> entity edges for associative recall.
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS concept_edges (
                id         BIGSERIAL PRIMARY KEY,
                user_id    UUID NOT NULL,
                src        TEXT NOT NULL,
                relation   TEXT NOT NULL,
                dst        TEXT NOT NULL,
                weight     REAL DEFAULT 1.0,
                created_at TIMESTAMPTZ DEFAULT now()
            );
            """
        )
        cur.execute("CREATE INDEX IF NOT EXISTS concept_edges_user_idx ON concept_edges (user_id);")
        # HNSW index for approximate nearest-neighbour search by cosine distance.
        # The operator class (vector_cosine_ops) must match the query operator (<=>).
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS agent_memory_embedding_idx
            ON agent_memory USING hnsw (embedding vector_cosine_ops);
            """
        )
        # Speed up the per-user filter.
        cur.execute(
            "CREATE INDEX IF NOT EXISTS agent_memory_user_idx ON agent_memory (user_id);"
        )
        conn.commit()

"""Vector store for RAG chunks (raw psycopg + pgvector, like the memory store).

Kept separate from the SQLAlchemy-managed collections/documents tables because
vector columns and operators are cleaner in raw SQL. init_chunks() is idempotent.
"""
import psycopg

from .. import config


def connect() -> psycopg.Connection:
    return psycopg.connect(config.DATABASE_URL, connect_timeout=5)


def init_chunks() -> None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS knowledge_chunks (
                id            BIGSERIAL PRIMARY KEY,
                document_id   UUID NOT NULL,
                collection_id UUID NOT NULL,
                chunk_index   INT NOT NULL,
                content       TEXT NOT NULL,
                embedding     VECTOR({config.EMBED_DIM}) NOT NULL,
                created_at    TIMESTAMPTZ DEFAULT now()
            );
            """
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS knowledge_chunks_embedding_idx "
            "ON knowledge_chunks USING hnsw (embedding vector_cosine_ops);"
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS knowledge_chunks_collection_idx "
            "ON knowledge_chunks (collection_id);"
        )
        conn.commit()

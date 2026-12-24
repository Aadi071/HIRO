"""SQLAlchemy engine, session factory, and declarative Base for HIRO app data.

App data (users, conversations, messages) is modeled with SQLAlchemy. The vector
memory table keeps its raw-psycopg + pgvector path (vector ops are cleaner in SQL).

`get_session()` is a context manager for a unit-of-work; `init_models()` creates
tables from the models (the dev shortcut — production uses Alembic migrations).
"""
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from .. import config


def _sqlalchemy_url(url: str) -> str:
    """Use the psycopg (v3) driver explicitly: postgresql:// -> postgresql+psycopg://."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


engine = create_engine(_sqlalchemy_url(config.DATABASE_URL), pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)
Base = declarative_base()


@contextmanager
def get_session():
    """Provide a transactional session scope: commit on success, roll back on error."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_models() -> None:
    """Create all app tables from the models. Dev convenience; prefer Alembic in prod."""
    from . import models  # noqa: F401 — ensure models register on Base.metadata

    Base.metadata.create_all(engine)

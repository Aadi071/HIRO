from src.db.base import Base
from src.db import models  # noqa: F401 — registers tables


def test_expected_tables_mapped():
    assert set(Base.metadata.tables.keys()) == {
        "users",
        "conversations",
        "messages",
        "collections",
        "documents",
    }


def test_conversation_scoped_by_user():
    cols = models.Conversation.__table__.columns.keys()
    assert "user_id" in cols


def test_message_belongs_to_conversation():
    cols = models.Message.__table__.columns.keys()
    assert "conversation_id" in cols and "role" in cols and "content" in cols

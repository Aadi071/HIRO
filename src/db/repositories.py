"""Data-access layer. Every conversation/message query is scoped by user_id here,
so isolation lives in one place instead of being sprinkled across the codebase.
"""
import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Collection, Conversation, Document, Message, User


class UserRepository:
    def __init__(self, session: Session):
        self.s = session

    def create(self, email: str, password_hash: str) -> User:
        user = User(email=email.lower().strip(), password_hash=password_hash)
        self.s.add(user)
        self.s.flush()  # populate user.id
        return user

    def get_by_email(self, email: str) -> Optional[User]:
        return self.s.scalar(select(User).where(User.email == email.lower().strip()))

    def get(self, user_id: uuid.UUID) -> Optional[User]:
        return self.s.get(User, user_id)


class ConversationRepository:
    def __init__(self, session: Session):
        self.s = session

    def create(self, user_id: uuid.UUID, title: str = "New conversation") -> Conversation:
        conv = Conversation(user_id=user_id, title=title)
        self.s.add(conv)
        self.s.flush()
        return conv

    def list_for_user(self, user_id: uuid.UUID) -> list[Conversation]:
        return list(
            self.s.scalars(
                select(Conversation)
                .where(Conversation.user_id == user_id)
                .order_by(Conversation.updated_at.desc())
            )
        )

    def get_for_user(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> Optional[Conversation]:
        """Fetch a conversation ONLY if it belongs to this user (ownership check)."""
        return self.s.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.user_id == user_id
            )
        )


class CollectionRepository:
    def __init__(self, session: Session):
        self.s = session

    def create(self, owner_id: uuid.UUID, name: str, shared: bool = False) -> Collection:
        col = Collection(owner_id=owner_id, name=name, shared=shared)
        self.s.add(col)
        self.s.flush()
        return col

    def list_for_user(self, user_id: uuid.UUID) -> list[Collection]:
        return list(
            self.s.scalars(
                select(Collection).where(
                    (Collection.owner_id == user_id) | (Collection.shared.is_(True))
                )
            )
        )

    def get_for_user(self, collection_id: uuid.UUID, user_id: uuid.UUID) -> Optional[Collection]:
        return self.s.scalar(
            select(Collection).where(
                Collection.id == collection_id,
                (Collection.owner_id == user_id) | (Collection.shared.is_(True)),
            )
        )


class DocumentRepository:
    def __init__(self, session: Session):
        self.s = session

    def create(self, collection_id: uuid.UUID, title: str, raw_text: str, source_type: str) -> Document:
        doc = Document(
            collection_id=collection_id, title=title, raw_text=raw_text, source_type=source_type
        )
        self.s.add(doc)
        self.s.flush()
        return doc

    def list_for_collection(self, collection_id: uuid.UUID) -> list[Document]:
        return list(
            self.s.scalars(
                select(Document)
                .where(Document.collection_id == collection_id)
                .order_by(Document.created_at.desc())
            )
        )

    def get(self, document_id: uuid.UUID) -> Optional[Document]:
        return self.s.get(Document, document_id)

    def set_status(self, document_id: uuid.UUID, status: str) -> None:
        doc = self.s.get(Document, document_id)
        if doc:
            doc.status = status
            self.s.flush()


class MessageRepository:
    def __init__(self, session: Session):
        self.s = session

    def add(
        self,
        conversation_id: uuid.UUID,
        role: str,
        content: str,
        tool_calls: Optional[dict] = None,
    ) -> Message:
        msg = Message(
            conversation_id=conversation_id, role=role, content=content, tool_calls=tool_calls
        )
        self.s.add(msg)
        self.s.flush()
        return msg

    def list_for_conversation(self, conversation_id: uuid.UUID) -> list[Message]:
        """Caller must have already verified the conversation belongs to the user."""
        return list(
            self.s.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.created_at)
            )
        )

"""Pydantic request/response models for the API."""
import uuid
from datetime import datetime

from pydantic import BaseModel


class SignupIn(BaseModel):
    email: str
    password: str


class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshIn(BaseModel):
    refresh_token: str


class MeOut(BaseModel):
    id: uuid.UUID
    email: str


class CreateConversationIn(BaseModel):
    title: str = "New conversation"


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    updated_at: datetime


class MessageIn(BaseModel):
    content: str


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    created_at: datetime


class RunOut(BaseModel):
    run_id: str


class FeedbackIn(BaseModel):
    note: str = ""  # optional: what was wrong / what you actually wanted


class FeedbackOut(BaseModel):
    stored: bool
    lesson: str | None = None


class CreateCollectionIn(BaseModel):
    name: str = "Knowledge"
    shared: bool = False


class CollectionOut(BaseModel):
    id: uuid.UUID
    name: str
    shared: bool


class UploadDocumentIn(BaseModel):
    title: str = "Untitled"
    text: str
    source_type: str = "text"


class DocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    status: str
    created_at: datetime


class TeachIn(BaseModel):
    text: str


class TeachOut(BaseModel):
    stored: bool
    edges: int = 0
    narrative: str | None = None
    conflict: str | None = None  # an existing fact this one appears to contradict

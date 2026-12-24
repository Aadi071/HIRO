"""Auth use-cases: signup and authenticate. Thin layer over the user repository
plus password hashing — the API endpoints (Phase 2) call these.
"""
from sqlalchemy.orm import Session

from ..db.models import User
from ..db.repositories import UserRepository
from . import security


class AuthError(Exception):
    """Raised for signup/login failures (duplicate email, bad credentials)."""


def signup(session: Session, email: str, password: str) -> User:
    if not email or "@" not in email:
        raise AuthError("A valid email is required.")
    if len(password) < 8:
        raise AuthError("Password must be at least 8 characters.")
    repo = UserRepository(session)
    if repo.get_by_email(email):
        raise AuthError("An account with that email already exists.")
    return repo.create(email, security.hash_password(password))


def authenticate(session: Session, email: str, password: str) -> User:
    repo = UserRepository(session)
    user = repo.get_by_email(email)
    # Verify even when the user is missing to avoid leaking which emails exist via timing.
    hashed = user.password_hash if user else security.hash_password("dummy")
    if not security.verify_password(password, hashed) or user is None:
        raise AuthError("Invalid email or password.")
    return user

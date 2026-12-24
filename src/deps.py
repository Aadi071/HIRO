"""FastAPI dependencies: a DB session and the current authenticated user."""
import uuid

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import bus, config
from .auth import security
from .db.base import SessionLocal
from .db.models import User
from .db.repositories import UserRepository

# auto_error=False so a missing token doesn't 403 before we can check LOCAL_MODE.
_bearer = HTTPBearer(auto_error=False)


def _local_user(db) -> User:
    """The single local user (created on first use) — used when LOCAL_MODE is on."""
    uid = uuid.UUID(config.DEFAULT_USER_ID)
    repo = UserRepository(db)
    user = repo.get(uid)
    if user is None:
        user = User(id=uid, email="local@hiro.local", password_hash="local-mode")
        db.add(user)
        db.flush()
    return user


def get_db():
    """Yield a request-scoped session; commit on success, roll back on error."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(_bearer),
    db=Depends(get_db),
) -> User:
    """Decode the Bearer JWT and load the user, or 401. In LOCAL_MODE, auth is
    bypassed entirely and everything runs as the single local user."""
    if config.LOCAL_MODE:
        return _local_user(db)
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = security.decode_token(creds.credentials)
        if payload.get("type") != "access":
            raise jwt.InvalidTokenError("not an access token")
        user_id = uuid.UUID(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")

    user = UserRepository(db).get(user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
    return user


def rate_limiter(name: str, limit: int, window: int = 60):
    """Build a dependency that authenticates AND rate-limits per user for `name`.

    Use in place of get_current_user on expensive endpoints; returns the user, or
    raises 429 when the per-user, per-window quota is exceeded.
    """

    def dep(user: User = Depends(get_current_user)) -> User:
        key = f"hiro:rl:{name}:{user.id}"
        if not bus.rate_limit_allow(bus.get_redis(), key, limit, window):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"Rate limit exceeded ({limit}/{window}s). Please slow down.",
            )
        return user

    return dep

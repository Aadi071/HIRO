"""Password hashing (Argon2) and JWT issue/verify.

Argon2 is the current best-practice password hash (memory-hard, resistant to GPU
cracking). JWTs are stateless: the API verifies the signature and reads the user id
from the token, so any replica can authenticate a request without shared session state.
"""
from datetime import datetime, timedelta, timezone

import jwt
from passlib.context import CryptContext

from .. import config

_pwd = CryptContext(schemes=["argon2"], deprecated="auto")


# --- passwords ---
def hash_password(password: str) -> str:
    return _pwd.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _pwd.verify(password, password_hash)
    except Exception:
        return False


# --- tokens ---
def _make_token(subject: str, ttl: timedelta, token_type: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(subject),
        "type": token_type,
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, config.JWT_SECRET, algorithm=config.JWT_ALG)


def create_access_token(user_id) -> str:
    return _make_token(user_id, timedelta(minutes=config.ACCESS_TOKEN_TTL_MIN), "access")


def create_refresh_token(user_id) -> str:
    return _make_token(user_id, timedelta(days=config.REFRESH_TOKEN_TTL_DAYS), "refresh")


def decode_token(token: str) -> dict:
    """Return the token payload, or raise jwt.InvalidTokenError (incl. expired/tampered)."""
    return jwt.decode(token, config.JWT_SECRET, algorithms=[config.JWT_ALG])

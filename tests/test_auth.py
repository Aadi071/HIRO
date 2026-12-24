from datetime import timedelta

import jwt
import pytest

from src.auth import security as s
from src.auth.service import AuthError, signup


def test_password_hash_roundtrip():
    h = s.hash_password("hunter2password")
    assert h.startswith("$argon2")
    assert s.verify_password("hunter2password", h)
    assert not s.verify_password("wrong", h)


def test_jwt_roundtrip_and_type():
    tok = s.create_access_token("uid-1")
    payload = s.decode_token(tok)
    assert payload["sub"] == "uid-1"
    assert payload["type"] == "access"


def test_jwt_tampered_rejected():
    tok = s.create_access_token("uid-1")
    with pytest.raises(jwt.InvalidTokenError):
        s.decode_token(tok + "x")


def test_jwt_expired_rejected():
    tok = s._make_token("u", timedelta(seconds=-1), "access")
    with pytest.raises(jwt.ExpiredSignatureError):
        s.decode_token(tok)


def test_signup_validation_runs_before_db():
    # Invalid inputs are rejected before any session is touched (so None is safe).
    with pytest.raises(AuthError):
        signup(None, "not-an-email", "longenoughpassword")
    with pytest.raises(AuthError):
        signup(None, "a@b.com", "short")

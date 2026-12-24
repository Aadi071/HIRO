"""JWT session endpoints: /auth/refresh validates token type; /auth/me is protected."""
from fastapi.testclient import TestClient

import src.api as api
from src.auth import security

client = TestClient(api.app)


def test_refresh_rejects_access_token():
    # An access token is not a refresh token — must be rejected (no DB needed).
    access = security.create_access_token("u1")
    assert client.post("/auth/refresh", json={"refresh_token": access}).status_code == 401


def test_refresh_rejects_garbage():
    assert client.post("/auth/refresh", json={"refresh_token": "not-a-jwt"}).status_code == 401


def test_me_requires_auth():
    assert client.get("/auth/me").status_code in (401, 403)

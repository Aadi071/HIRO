"""End-to-end UI smoke tests (Playwright) against a LIVE HIRO instance.

These are NOT part of the unit suite (they need the app running + a browser).
Run them separately:

    # start HIRO in local mode first (LOCAL_MODE=true), then:
    pip install pytest-playwright
    playwright install chromium
    pytest tests/e2e -q

Set HIRO_URL to point elsewhere (default http://localhost:8000).
"""
import os

import pytest

URL = os.getenv("HIRO_URL", "http://localhost:8000")


@pytest.fixture(scope="module")
def _skip_if_down():
    import urllib.request

    try:
        urllib.request.urlopen(URL + "/health", timeout=2)
    except Exception:
        pytest.skip(f"HIRO not reachable at {URL} — start it before running e2e tests")


def test_landing_or_app_loads(page, _skip_if_down):
    page.goto(URL)
    page.wait_for_load_state("networkidle")
    body = page.inner_text("body")
    # Either the marketing landing (multi-user) or the chat app (LOCAL_MODE).
    assert "HIRO" in body
    assert ("Launch HIRO" in body) or page.locator("#q").count() > 0
    page.screenshot(path="e2e-hiro-home.png")


def test_favicon_served(page, _skip_if_down):
    resp = page.request.get(URL + "/favicon.svg")
    assert resp.ok
    assert "svg" in resp.headers.get("content-type", "")


def test_health_ready_shape(page, _skip_if_down):
    resp = page.request.get(URL + "/health/ready")
    data = resp.json()
    assert "checks" in data and "db" in data["checks"] and "redis" in data["checks"]

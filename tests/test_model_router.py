from src import config
from src.model_router import ModelRouter


def test_default_routes_everything_local(monkeypatch):
    monkeypatch.setattr(config, "HEAVY_ENABLED", False)
    r = ModelRouter()
    assert r.heavy_enabled is False
    c_chat, m_chat = r.for_task("chat")
    c_heavy, m_heavy = r.for_task("heavy")
    assert c_chat is c_heavy and m_chat == m_heavy


def test_heavy_enabled_routes_heavy_to_hosted(monkeypatch):
    monkeypatch.setattr(config, "HEAVY_ENABLED", True)
    monkeypatch.setattr(config, "HEAVY_API_KEY", "dummy")
    monkeypatch.setattr(config, "HEAVY_MODEL", "big-model")
    r = ModelRouter()
    assert r.heavy_enabled is True
    c_chat, _ = r.for_task("chat")
    c_heavy, m_heavy = r.for_task("heavy")
    assert m_heavy == "big-model"
    assert c_heavy is not c_chat
    # embeddings always local (same client as chat)
    ec, _ = r.embed_client()
    assert ec is c_chat

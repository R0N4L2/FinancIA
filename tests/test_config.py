import importlib

import config


def test_model_comes_from_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    assert importlib.reload(config).ANTHROPIC_MODEL == "claude-haiku-5-5"


def test_model_default_is_current(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)   # sin el .env local
    assert importlib.reload(config).ANTHROPIC_MODEL == "claude-sonnet-5-5"

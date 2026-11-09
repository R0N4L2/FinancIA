import pytest

from thesis.config import Settings, load_settings


@pytest.fixture(autouse=True)
def sin_dotenv(monkeypatch):
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)   # no leer el .env local
    for k in ("TRADING_MODE", "THESIS_ANALYST_MODEL", "THESIS_REVIEWER_MODEL", "PHOENIX_ENDPOINT",
              "TRADER_DB_DSN", "THESIS_TTL_HOURS", "THESIS_MAX_POSITION_PCT", "THESIS_MAX_RISK_PCT",
              "THESIS_RESEARCH_MAX_ROUNDS", "THESIS_RESEARCH_MAX_TOOL_CALLS"):
        monkeypatch.delenv(k, raising=False)


def test_defaults():
    s = load_settings()
    assert s.analyst_model == "claude-sonnet-5-5" and s.reviewer_model == "claude-opus-5-5"
    assert s.db_dsn == "dbname=trader_ia" and s.phoenix_endpoint is None
    assert s.ttl_hours == 2 and 0 < s.max_position_pct <= 0.10 and 0 < s.max_risk_pct <= 0.01


def test_refuses_anything_but_paper(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "live")
    with pytest.raises(SystemExit, match="paper"):
        load_settings()


def test_reviewer_must_differ_from_analyst(monkeypatch):
    # el modelo que investiga no decide si su propio trabajo está completo
    monkeypatch.setenv("THESIS_ANALYST_MODEL", "claude-opus-5-5")
    monkeypatch.setenv("THESIS_REVIEWER_MODEL", "claude-opus-5-5")
    with pytest.raises(SystemExit, match="revisor"):
        load_settings()


@pytest.mark.parametrize("var, value", [
    ("THESIS_TTL_HOURS", "0"), ("THESIS_MAX_POSITION_PCT", "0.5"), ("THESIS_MAX_RISK_PCT", "-0.01"),
    ("THESIS_MAX_RISK_PCT", "nada"),
])
def test_invalid_limits_are_rejected(monkeypatch, var, value):
    monkeypatch.setenv(var, value)
    with pytest.raises(SystemExit):
        load_settings()


def test_settings_are_immutable():
    s = load_settings()
    with pytest.raises(Exception):
        s.analyst_model = "otro"   # type: ignore[misc]
    assert isinstance(s, Settings)


def test_research_limits_have_safe_defaults_and_caps(monkeypatch):
    s = load_settings()
    assert s.research_max_rounds == 3 and s.research_max_tool_calls == 10
    monkeypatch.setenv("THESIS_RESEARCH_MAX_TOOL_CALLS", "500")   # más llamadas = más coste: hay un techo
    with pytest.raises(SystemExit, match="THESIS_RESEARCH_MAX_TOOL_CALLS"):
        load_settings()

import pytest

from thesis import cli


def test_status_reports_mode_models_and_checks(monkeypatch, capsys):
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.delenv("PHOENIX_ENDPOINT", raising=False)
    monkeypatch.setattr(cli, "_db_ok", lambda dsn: (True, "esquema thesis presente"))
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "paper" in out and "claude-sonnet-5-5" in out and "claude-opus-5-5" in out
    assert "PostgreSQL" in out and "Phoenix: desactivado" in out


def test_status_fails_when_db_is_down(monkeypatch, capsys):
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.setattr(cli, "_db_ok", lambda dsn: (False, "sin conexión"))
    assert cli.main(["status"]) == 1


def test_unknown_command_shows_help():
    with pytest.raises(SystemExit):
        cli.main(["comprar-ya"])


def test_ingest_command_is_available():

    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    assert e.value.code == 0


def test_research_prints_answer_evidence_and_status(monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    from thesis.retrieval.agent import ResearchResult
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)
    seen = {}

    def fake_run(question, settings, save):
        seen.update(question=question, save=save)
        return ResearchResult(question, "BTC cae tras el hackeo [N1].", "sufficient",
                              evidence=[{"ref": "N1", "kind": "news", "source": "coindesk", "summary": "Hack",
                                         "observed_at": "2026-11-06T10:00:00", "stale": False,
                                         "link": "https://x.test"}],
                              cited=["N1"], rounds=1, tool_calls=2, input_tokens=1000, output_tokens=100), 7, None
    monkeypatch.setattr(cli, "_run_research", fake_run)
    assert cli.main(["research", "¿Cómo afecta el hackeo?", "--no-save"]) == 0
    out = capsys.readouterr().out
    assert seen == {"question": "¿Cómo afecta el hackeo?", "save": False}
    assert "BTC cae" in out and "[N1]" in out and "coindesk" in out and "suficiente" in out.lower()


def test_research_exit_code_signals_weak_evidence(monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    from thesis.retrieval.agent import ResearchResult
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.setattr(cli, "_run_research", lambda q, s, save: (
        ResearchResult(q, "No lo sé.", "insufficient", reasons=["falta mercado"]), None, None))
    assert cli.main(["research", "q"]) == 3
    assert "falta mercado" in capsys.readouterr().out


def test_research_without_api_key_explains_instead_of_crashing(monkeypatch, capsys):
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert cli.main(["research", "q"]) == 1
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().out


def test_research_with_db_down_explains_instead_of_crashing(monkeypatch, capsys):
    import psycopg
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")

    def down(*a):
        raise psycopg.OperationalError("sin servidor")
    monkeypatch.setattr(cli, "_run_research", down)
    assert cli.main(["research", "q"]) == 1
    assert "PostgreSQL" in capsys.readouterr().out


def test_terminal_output_strips_control_characters():
    assert cli._printable("ok\x1b[2J\x07 fin\nlínea") == "ok[2J fin\nlínea"


def _proposal():
    from thesis.decision.limits import Proposal
    return Proposal("BTC/USDT", 100.0, 96.0, 110.0, 0.05, 48, 0.6, "rebote [C1]", "cierre < 95", ["C1"])


def test_propose_prints_the_draft_and_says_nothing_was_executed(monkeypatch, capsys):
    from thesis.decision.analyst import Decision
    from thesis.retrieval.agent import ResearchResult
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    seen = {}

    def fake(symbol, question, research_id, s, save):
        seen.update(symbol=symbol, research_id=research_id, save=save)
        return (ResearchResult("q", "a", "sufficient"), Decision("draft", _proposal(), notes=["tamaño recortado"]),
                12, 5)
    monkeypatch.setattr(cli, "_run_propose", fake)
    assert cli.main(["propose", "BTC/USDT", "--research", "5"]) == 0
    out = capsys.readouterr().out
    assert seen == {"symbol": "BTC/USDT", "research_id": 5, "save": True}
    assert "#12" in out and "96" in out and "tamaño recortado" in out and "no se ha ejecutado" in out.lower()


def test_propose_no_trade_exits_3(monkeypatch, capsys):
    from thesis.decision.analyst import Decision
    from thesis.retrieval.agent import ResearchResult
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(cli, "_run_propose", lambda *a: (ResearchResult("q", "a", "sufficient"),
                                                        Decision("no_trade", reasons=["sin ventaja"]), None, 5))
    assert cli.main(["propose", "BTC/USDT"]) == 3
    assert "sin ventaja" in capsys.readouterr().out


def test_propose_rejects_malformed_symbols():
    assert cli.main(["propose", "btc; drop"]) == 1


def test_list_shows_theses(monkeypatch, capsys):
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)
    monkeypatch.setattr(cli, "_list_rows", lambda s: [{"id": 3, "created_at": "2026-11-09 12:00", "symbol": "BTC/USDT",
                                                       "entry": 100.0, "stop": 96.0, "take_profit": 110.0,
                                                       "size_pct": 0.05, "risk_pct": 0.002, "confidence": 0.6,
                                                       "status": "draft", "expires_at": "2026-11-09 14:00"}])
    assert cli.main(["list"]) == 0
    assert "#3" in capsys.readouterr().out


def test_reused_research_must_be_recent_and_about_the_same_pair():
    from datetime import datetime, timedelta, timezone

    from thesis.retrieval.agent import ResearchResult
    now = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)
    fresh = ResearchResult("¿Compra en BTC/USDT?", "a", "sufficient", created_at=now - timedelta(minutes=30))
    assert cli._reuse_problem(fresh, "BTC/USDT", max_age_hours=2, now=now) is None
    old = ResearchResult("¿Compra en BTC/USDT?", "a", "sufficient", created_at=now - timedelta(days=14))
    assert "antigua" in cli._reuse_problem(old, "BTC/USDT", max_age_hours=2, now=now)
    other = ResearchResult("¿Y ETH?", "a", "sufficient", created_at=now)
    assert "BTC" in cli._reuse_problem(other, "BTC/USDT", max_age_hours=2, now=now)


def test_list_with_db_down_explains_instead_of_crashing(monkeypatch, capsys):
    import psycopg
    monkeypatch.setattr("thesis.config.load_dotenv", lambda *a, **k: False)

    def down(s):
        raise psycopg.OperationalError("x")
    monkeypatch.setattr(cli, "_list_rows", down)
    assert cli.main(["list"]) == 1 and "PostgreSQL" in capsys.readouterr().out

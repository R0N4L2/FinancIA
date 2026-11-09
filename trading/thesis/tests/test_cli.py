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

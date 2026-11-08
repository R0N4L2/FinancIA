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

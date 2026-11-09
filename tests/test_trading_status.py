import json

import psycopg2
import pytest

import agent.financial_agent as fa
from agent.tools import TOOLS
from config import TRADER_DB_DSN
from data import trading_status


def test_tool_is_declared_read_only():
    tool = next(t for t in TOOLS if t["name"] == "get_trading_status")
    assert "solo lectura" in tool["description"].lower()
    assert tool["input_schema"]["required"] == []


def test_run_tool_dispatches_with_symbol(monkeypatch):
    seen = {}

    def _fake(symbol=None):
        seen["symbol"] = symbol
        return {"bots": {}, "symbol": symbol}

    monkeypatch.setattr(fa, "get_trading_status", _fake)
    result = json.loads(fa.run_tool("get_trading_status", {"symbol": "btc/usdt"}))
    assert seen["symbol"] == "BTC/USDT" and result["symbol"] == "BTC/USDT"


def test_run_tool_without_symbol(monkeypatch):
    monkeypatch.setattr(fa, "get_trading_status", lambda symbol=None: {"symbol": symbol})
    assert json.loads(fa.run_tool("get_trading_status", {})) == {"symbol": None}


def test_bot_summary_math():
    closed = [(0.02, 20.0), (-0.01, -10.0), (0.03, 30.0)]
    s = trading_status.summarize_bot(open_count=1, closed=closed)
    assert s["open_trades"] == 1 and s["closed_trades"] == 3
    assert s["realized_pnl_usdt"] == pytest.approx(40.0)
    assert s["win_rate_pct"] == pytest.approx(66.7, abs=0.1)


def test_bot_summary_empty():
    s = trading_status.summarize_bot(open_count=0, closed=[])
    assert s["closed_trades"] == 0 and s["win_rate_pct"] is None


def _trader_db_available() -> bool:
    try:
        psycopg2.connect(TRADER_DB_DSN, connect_timeout=2).close()
        return True
    except psycopg2.Error:
        return False


@pytest.mark.skipif(not _trader_db_available(), reason="PostgreSQL de trader-ia no disponible")
def test_reads_real_trader_db_without_writing():
    status = trading_status.get_trading_status("BTC/USDT")
    assert status["mode"] == "simulación (dry-run): no hay dinero real"
    assert set(status["bots"]) == {"bot_baseline", "bot_ai"}
    assert all(r["symbol"] == "BTC/USDT" for r in status["risk"])

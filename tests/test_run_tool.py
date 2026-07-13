import json
import pandas as pd
import agent.financial_agent as fa


def test_run_tool_get_price(monkeypatch):
    monkeypatch.setattr(fa, "fetch_ticker", lambda symbol, exchange="binance": {"price": 42000.0, "symbol": symbol})
    result = json.loads(fa.run_tool("get_price", {"symbol": "BTC/USDT"}))
    assert result == {"price": 42000.0, "symbol": "BTC/USDT"}


def test_run_tool_unknown_tool_returns_error():
    result = json.loads(fa.run_tool("does_not_exist", {}))
    assert "error" in result
    assert "does_not_exist" in result["error"]


def test_run_tool_catches_exceptions(monkeypatch):
    def _boom(symbol, exchange="binance"):
        raise RuntimeError("network down")

    monkeypatch.setattr(fa, "fetch_ticker", _boom)
    result = json.loads(fa.run_tool("get_price", {"symbol": "BTC/USDT"}))
    assert result == {"error": "network down"}


def test_run_tool_get_stock_news(monkeypatch):
    monkeypatch.setattr(fa, "get_stock_news", lambda ticker, limit=10: [{"title": "AAPL up"}])
    result = json.loads(fa.run_tool("get_stock_news", {"ticker": "AAPL"}))
    assert result == {"news": [{"title": "AAPL up"}]}


def test_run_tool_get_market_news_uses_default_query(monkeypatch):
    seen = {}

    def _fake_market_news(query="mercado bursátil", limit=10):
        seen["query"] = query
        return [{"title": "market update"}]

    monkeypatch.setattr(fa, "get_market_news", _fake_market_news)
    result = json.loads(fa.run_tool("get_market_news", {}))
    assert seen["query"] == "mercado bursátil"
    assert result == {"news": [{"title": "market update"}]}


def test_run_tool_get_price_history_db_empty(monkeypatch):
    monkeypatch.setattr(fa, "query_ohlcv", lambda *a, **k: pd.DataFrame())
    result = json.loads(fa.run_tool("get_price_history_db", {"asset_class": "crypto", "symbol": "BTC/USDT"}))
    assert "error" in result


def test_run_tool_get_price_history_db_with_data(monkeypatch):
    df = pd.DataFrame({
        "date": pd.to_datetime(["2024-01-01", "2024-01-02"], utc=True),
        "open": [100.0, 101.0], "high": [102.0, 103.0], "low": [99.0, 100.0],
        "close": [101.0, 102.0], "volume": [1000.0, 1100.0],
    })
    monkeypatch.setattr(fa, "query_ohlcv", lambda *a, **k: df)
    result = json.loads(fa.run_tool(
        "get_price_history_db", {"asset_class": "crypto", "symbol": "BTC/USDT"}
    ))
    assert result["rows"] == 2
    assert result["last_close"] == 102.0
    assert result["max_price"] == 103.0
    assert result["min_price"] == 99.0

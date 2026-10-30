import sqlite3
from datetime import datetime, timezone

import pytest

from trader.bridges.history import read_financia_ohlcv
from trader.bridges.supabase import SCHEMA, risk_rows, trade_rows


@pytest.fixture
def financia_db(tmp_path):
    path = tmp_path / "financia.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE ohlcv (asset_class TEXT, symbol TEXT, timeframe TEXT, ts INTEGER, open REAL, "
                 "high REAL, low REAL, close REAL, volume REAL, source TEXT)")
    conn.executemany("INSERT INTO ohlcv VALUES (?,?,?,?,?,?,?,?,?,?)", [
        ("crypto", "BTC/USDT", "1d", 1_514_764_800_000, 1, 2, 0.5, 1.5, 10, "binance"),   # 2018-01-01
        ("crypto", "BTC/USDT", "1d", 1_514_851_200_000, 1.5, 2, 1, 1.8, 12, "binance"),
        ("stock", "AAPL", "1d", 1_514_764_800_000, 1, 1, 1, 1, 1, "yfinance"),           # acciones: fuera
        ("crypto", "ADA/USDT", "1d", 1_514_764_800_000, 1, 1, 1, 1, 1, "binance"),       # no está en la lista
    ])
    conn.commit()
    conn.close()
    return path


def test_reads_only_requested_crypto_daily(financia_db):
    rows = read_financia_ohlcv(financia_db, ["BTC/USDT", "ETH/USDT"])
    assert [r[0] for r in rows] == ["BTC/USDT", "BTC/USDT"]
    sym, tf, ts, o, h, l, c, v = rows[0]
    assert tf == "1d" and ts == datetime(2018, 1, 1, tzinfo=timezone.utc) and c == 1.5


def test_missing_db_is_an_empty_result(tmp_path):
    assert read_financia_ohlcv(tmp_path / "no.db", ["BTC/USDT"]) == []


def test_risk_rows_flatten_the_report():
    var_report = [("BTC/USDT", 0.44, 0.035, 0.051)]
    weights = [("hrp", "BTC/USDT", 0.2)]
    rows = risk_rows("2026-10-30T00:00:00+00:00", var_report, weights)
    assert ("2026-10-30T00:00:00+00:00", "BTC/USDT", "vol_annual", 0.44) in rows
    assert ("2026-10-30T00:00:00+00:00", "BTC/USDT", "weight_hrp", 0.2) in rows
    assert len(rows) == 4


def test_trade_rows_tag_the_bot():
    t = (7, "ETH/USDT", False, "2026-10-30T01:00", "2026-10-30T05:00", 1000.0, 0.012, 12.0, "roi", "ema_cross")
    assert trade_rows("bot_ai", [t]) == [("bot_ai", *t)]


def test_supabase_tables_are_read_only_for_the_dashboard():
    for table in ("trading_risk", "trading_trades", "trading_ai_decisions"):
        assert f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY" in SCHEMA
        assert f'ON {table} FOR SELECT USING (true)' in SCHEMA
    assert "INSERT" not in SCHEMA.split("POLICY", 1)[1]  # ninguna política de escritura

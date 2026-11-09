"""Señales técnicas calculadas en código (no por el modelo), sobre velas cerradas."""
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from thesis.decision.signals import atr, rsi, sma, technical_snapshot

NOW = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)


def test_sma():
    assert sma([1, 2, 3, 4], 2) == 3.5 and sma([1], 2) is None


def test_rsi_extremes_and_midpoint():
    assert rsi(list(range(1, 40))) == 100
    assert rsi(list(range(40, 1, -1))) == 0
    assert 45 < rsi([10, 11] * 20) < 55
    assert rsi([1, 2, 3]) is None


def test_atr_of_constant_range_is_that_range():
    rows = [(10.0, 12.0, 8.0, 10.0)] * 30   # open, high, low, close
    assert atr(rows) == pytest.approx(4.0)


@pytest.fixture
def conn():
    try:
        c = psycopg.connect("dbname=trader_ia", connect_timeout=3, autocommit=True)
    except psycopg.Error:
        pytest.skip("PostgreSQL no disponible")
    with c.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS t_sig CASCADE; CREATE SCHEMA t_sig")
        cur.execute("CREATE TABLE t_sig.ohlcv (symbol text, timeframe text, ts timestamptz, open float8, "
                    "high float8, low float8, close float8, volume float8)")
        rows = []
        for tf, step, n in (("1h", timedelta(hours=1), 250), ("4h", timedelta(hours=4), 250),
                            ("1d", timedelta(days=1), 250)):
            for i in range(n):   # tendencia alcista limpia; la última vela está abierta y es absurda
                ts = NOW - step * (n - 1 - i)
                c_ = 100 + i
                if i == n - 1:
                    c_ = 1
                rows.append(("BTC/USDT", tf, ts, c_ - 0.5, c_ + 1, c_ - 1, c_, 10))
        cur.executemany("INSERT INTO t_sig.ohlcv VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", rows)
    yield c
    with c.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS t_sig CASCADE")
    c.close()


def test_snapshot_uses_closed_candles_and_detects_uptrend(conn):
    s = technical_snapshot(conn, "BTC/USDT", now=NOW, schema="t_sig")
    assert s["price"] == 348 and s["price_at"] == (NOW - timedelta(hours=1)).isoformat()   # sin la vela abierta
    assert s["trend_1d"] == "alcista" and s["stale"] is False
    assert s["1h"]["rsi14"] == 100 and s["1h"]["atr14"] > 0 and s["4h"]["low20"] < s["price"]


def test_each_frame_reports_staleness_and_old_daily_data_hides_the_trend(conn):
    s = technical_snapshot(conn, "BTC/USDT", now=NOW + timedelta(minutes=30), schema="t_sig")
    assert s["1h"]["stale"] is False and "change_24_bars" in s["1h"]
    later = technical_snapshot(conn, "BTC/USDT", now=NOW + timedelta(days=3), schema="t_sig")
    assert later["stale"] and later["1d"]["stale"] and later["trend_1d"] == "desconocida"


def test_price_older_than_about_an_hour_is_stale(conn):
    assert technical_snapshot(conn, "BTC/USDT", now=NOW + timedelta(hours=2, minutes=30), schema="t_sig")["stale"]


def test_snapshot_without_data_raises(conn):
    with pytest.raises(LookupError):
        technical_snapshot(conn, "ETH/USDT", now=NOW, schema="t_sig")


def test_fresh_signals_use_the_live_price_and_fail_closed(conn):
    from thesis.decision.signals import fresh_signals
    s = fresh_signals(conn, "BTC/USDT", now=NOW, schema="t_sig", price_fn=lambda sym: 351.5)
    assert s["price"] == 351.5 and s["candle_close"] == 348 and not s["stale"]
    s = fresh_signals(conn, "BTC/USDT", now=NOW, schema="t_sig", price_fn=lambda sym: None)
    assert s["stale"] and "vivo" in s["price_source"]


def test_binance_symbol_mapping():
    from thesis.decision.signals import binance_symbol
    assert binance_symbol("BTC/USDT") == "BTCUSDT"

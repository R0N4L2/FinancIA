import pytest

from trader.bridges.history import import_history
from trader.db import connect


@pytest.fixture
def conn():
    c = connect()
    if c is None:
        pytest.skip("PostgreSQL no disponible")
    yield c
    c.rollback()  # nada de lo que hace el test queda guardado
    c.close()


def test_imports_only_missing_crypto_daily_candles(conn):
    with conn.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS financia")
        cur.execute("CREATE TABLE IF NOT EXISTS financia.ohlcv (asset_class text, symbol text, timeframe text, "
                    "ts bigint, open float8, high float8, low float8, close float8, volume float8, source text)")
        cur.executemany("INSERT INTO financia.ohlcv VALUES (%s,%s,%s,%s,1,2,0.5,1.5,10,'test')", [
            ("crypto", "TEST/USDT", "1d", 946_684_800_000),   # 2000-01-01: no existe en market.ohlcv
            ("stock", "TEST/USDT", "1d", 946_771_200_000),    # acciones: fuera
            ("crypto", "TEST/USDT", "1h", 946_771_200_000),   # no diaria: fuera
        ])
    assert import_history(conn, ["TEST/USDT"]) == 1
    assert import_history(conn, ["TEST/USDT"]) == 0       # idempotente
    with conn.cursor() as cur:
        cur.execute("SELECT timeframe, (ts AT TIME ZONE 'UTC')::date, close FROM market.ohlcv WHERE symbol = 'TEST/USDT'")
        assert [tuple(map(str, r)) for r in cur.fetchall()] == [("1d", "2000-01-01", "1.5")]


def test_never_overwrites_existing_candles(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT symbol, ts, close FROM market.ohlcv WHERE timeframe = '1d' ORDER BY ts DESC LIMIT 1")
        sym, ts, close = cur.fetchone()
        cur.execute("CREATE SCHEMA IF NOT EXISTS financia")
        cur.execute("CREATE TABLE IF NOT EXISTS financia.ohlcv (asset_class text, symbol text, timeframe text, "
                    "ts bigint, open float8, high float8, low float8, close float8, volume float8, source text)")
        ms = int(ts.timestamp() * 1000)
        cur.execute("UPDATE financia.ohlcv SET close = -999 WHERE asset_class = 'crypto' AND symbol = %s "
                    "AND timeframe = '1d' AND ts = %s", (sym, ms))
        if cur.rowcount == 0:
            cur.execute("INSERT INTO financia.ohlcv VALUES ('crypto', %s, '1d', %s, 1, 1, 1, -999, 1, 'test')",
                        (sym, ms))
    import_history(conn, [sym])
    with conn.cursor() as cur:
        cur.execute("SELECT close FROM market.ohlcv WHERE symbol = %s AND timeframe = '1d' AND ts = %s", (sym, ts))
        assert cur.fetchone()[0] == close

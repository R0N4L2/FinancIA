"""Puente FinancIA -> trader-ia: el histórico diario de hasta 10 años (SQLite de FinancIA)
alimenta market.ohlcv, así el VaR, GARCH y los pesos de cartera usan más historia.

Solo inserta velas que no estén (ON CONFLICT DO NOTHING): nunca pisa las de Freqtrade.
Uso: uv run python -m trader.bridges.history
"""
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ..db import ROOT, connect
from ..jobs import SYMBOLS

FINANCIA_DB = Path(os.getenv("FINANCIA_DB", ROOT.parent.parent / "data" / "historical" / "financia.db"))


def read_financia_ohlcv(path: Path, symbols: list[str]) -> list[tuple]:
    if not Path(path).exists():
        return []
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        marks = ",".join("?" * len(symbols))
        cur = conn.execute(f"SELECT symbol, timeframe, ts, open, high, low, close, volume FROM ohlcv "
                           f"WHERE asset_class = 'crypto' AND timeframe = '1d' AND symbol IN ({marks}) "
                           f"ORDER BY symbol, ts", symbols)
        return [(s, tf, datetime.fromtimestamp(ts / 1000, tz=timezone.utc), o, h, l, c, v)
                for s, tf, ts, o, h, l, c, v in cur]
    finally:
        conn.close()


def main() -> None:
    rows = read_financia_ohlcv(FINANCIA_DB, SYMBOLS)
    if not rows:
        raise SystemExit(f"Sin velas en {FINANCIA_DB} (¿corriste scripts/backfill_historical.py en FinancIA?)")
    conn = connect()
    if conn is None:
        raise SystemExit("PostgreSQL no disponible")
    with conn, conn.cursor() as cur:
        cur.executemany("INSERT INTO market.ohlcv (symbol, timeframe, ts, open, high, low, close, volume) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", rows)
    print(f"{len(rows)} velas diarias leídas de FinancIA")


if __name__ == "__main__":
    main()

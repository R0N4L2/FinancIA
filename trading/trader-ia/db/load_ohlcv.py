"""Carga en PostgreSQL las velas que Freqtrade descarga (user_data/data/binance/*.feather).

Se puede ejecutar las veces que haga falta: solo inserta lo que no está.
Uso: uv run python db/load_ohlcv.py
"""
import io
import os
from pathlib import Path

import pandas as pd
import psycopg

DATA_DIR = Path(__file__).resolve().parent.parent / "user_data" / "data" / "binance"
DSN = os.getenv("TRADER_DB_DSN", "dbname=trader_ia")


def load_file(cur, path: Path) -> int:
    pair, timeframe = path.stem.rsplit("-", 1)
    symbol = pair.replace("_", "/")
    df = pd.read_feather(path)
    df = df.rename(columns={"date": "ts"})[["ts", "open", "high", "low", "close", "volume"]]
    df.insert(0, "timeframe", timeframe)
    df.insert(0, "symbol", symbol)

    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False)
    buf.seek(0)
    cur.execute("CREATE TEMP TABLE IF NOT EXISTS staging (LIKE market.ohlcv) ON COMMIT DELETE ROWS")
    with cur.copy("COPY staging FROM STDIN WITH (FORMAT csv)") as copy:
        copy.write(buf.read())
    cur.execute("INSERT INTO market.ohlcv SELECT * FROM staging ON CONFLICT DO NOTHING")
    return cur.rowcount


def main() -> None:
    files = sorted(DATA_DIR.glob("*.feather"))
    with psycopg.connect(DSN) as conn:
        for path in files:
            with conn.cursor() as cur:
                inserted = load_file(cur, path)
            conn.commit()
            print(f"{path.name}: {inserted} velas nuevas")


if __name__ == "__main__":
    main()

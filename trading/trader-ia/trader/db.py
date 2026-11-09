"""Acceso a PostgreSQL. Si la base de datos no está disponible, los trabajos siguen funcionando
con los archivos de Freqtrade y guardan el resultado en JSON."""
import os
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "user_data" / "data" / "binance"
DSN = os.getenv("TRADER_DB_DSN", "dbname=trader_ia")


def connect():
    import psycopg
    try:
        return psycopg.connect(DSN, connect_timeout=3)
    except Exception:
        return None


FIELDS = ("open", "high", "low", "close", "volume")


def load_closes(symbols: list[str], timeframe: str = "1d", conn=None, field: str = "close") -> pd.DataFrame:
    """Una columna OHLCV (cierre por defecto) por símbolo, con índice temporal. Lee de la DB si hay conexión."""
    if field not in FIELDS:
        raise ValueError(f"campo desconocido: {field}")
    if conn is not None:
        df = pd.read_sql(
            f"SELECT ts, symbol, {field} FROM market.ohlcv WHERE timeframe = %(tf)s AND symbol = ANY(%(s)s)",
            conn, params={"tf": timeframe, "s": symbols})
        if not df.empty:
            return df.pivot(index="ts", columns="symbol", values=field).sort_index()
    frames = {}
    for sym in symbols:
        f = DATA_DIR / f"{sym.replace('/', '_')}-{timeframe}.feather"
        d = pd.read_feather(f)
        frames[sym] = d.set_index("date")[field]
    return pd.DataFrame(frames).sort_index()

"""Base de datos histórica local (SQLite) — precios OHLCV de largo plazo (hasta 10 años).

Persiste velas diarias de crypto (CCXT) y acciones (yfinance) para no depender
de llamadas en vivo cada vez que se necesita historia larga. Idempotente vía
upsert: correr el backfill varias veces no duplica filas.
"""

import os
import sqlite3
import pandas as pd

_DB_DIR = os.path.join(os.path.dirname(__file__), "historical")
_DB_PATH = os.path.join(_DB_DIR, "financia.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ohlcv (
    asset_class TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    ts INTEGER NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    source TEXT,
    PRIMARY KEY (asset_class, symbol, timeframe, ts)
);
CREATE INDEX IF NOT EXISTS idx_ohlcv_lookup ON ohlcv (asset_class, symbol, timeframe, ts);
"""


def get_connection() -> sqlite3.Connection:
    os.makedirs(_DB_DIR, exist_ok=True)
    conn = sqlite3.connect(_DB_PATH)
    conn.executescript(_SCHEMA)
    return conn


def init_db() -> None:
    """Crea el esquema si no existe. Seguro de llamar repetidamente."""
    conn = get_connection()
    conn.close()


def _normalize_df(df: pd.DataFrame) -> pd.DataFrame:
    """Acepta DataFrames estilo yfinance (DatetimeIndex + Open/High/Low/Close/Volume)
    o estilo CCXT (columna 'timestamp' en ms + open/high/low/close/volume)."""
    out = df.copy()
    out.columns = [str(c).lower() for c in out.columns]

    if "timestamp" in out.columns:
        ts_ms = pd.to_numeric(out["timestamp"], errors="coerce")
    else:
        idx = pd.to_datetime(out.index, utc=True).tz_localize(None)
        ts_ms = ((idx - pd.Timestamp("1970-01-01")) // pd.Timedelta("1ms")).to_series(index=out.index)

    out["ts"] = ts_ms.values
    out = out[["ts", "open", "high", "low", "close", "volume"]].dropna(subset=["ts"])
    out["ts"] = out["ts"].astype("int64")
    return out


def upsert_ohlcv(df: pd.DataFrame, asset_class: str, symbol: str, timeframe: str, source: str) -> int:
    """Inserta/actualiza velas OHLCV. Devuelve el número de filas escritas."""
    if df is None or len(df) == 0:
        return 0

    norm = _normalize_df(df)
    if norm.empty:
        return 0

    rows = [
        (asset_class, symbol, timeframe, int(r.ts), float(r.open), float(r.high),
         float(r.low), float(r.close), float(r.volume) if pd.notna(r.volume) else 0.0, source)
        for r in norm.itertuples(index=False)
    ]

    conn = get_connection()
    try:
        conn.executemany(
            """INSERT INTO ohlcv (asset_class, symbol, timeframe, ts, open, high, low, close, volume, source)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(asset_class, symbol, timeframe, ts) DO UPDATE SET
                   open=excluded.open, high=excluded.high, low=excluded.low,
                   close=excluded.close, volume=excluded.volume, source=excluded.source""",
            rows,
        )
        conn.commit()
    finally:
        conn.close()
    return len(rows)


def query_ohlcv(asset_class: str, symbol: str, timeframe: str = "1d",
                start_ts: int | None = None, end_ts: int | None = None) -> pd.DataFrame:
    """Devuelve un DataFrame ordenado por fecha con las velas guardadas localmente."""
    conn = get_connection()
    try:
        query = "SELECT ts, open, high, low, close, volume, source FROM ohlcv WHERE asset_class=? AND symbol=? AND timeframe=?"
        params: list = [asset_class, symbol, timeframe]
        if start_ts is not None:
            query += " AND ts >= ?"
            params.append(start_ts)
        if end_ts is not None:
            query += " AND ts <= ?"
            params.append(end_ts)
        query += " ORDER BY ts ASC"
        df = pd.read_sql(query, conn, params=params)
    finally:
        conn.close()

    if not df.empty:
        df["date"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df


def coverage_report() -> pd.DataFrame:
    """Cobertura real por símbolo: fecha más antigua, más reciente, y cantidad de velas."""
    conn = get_connection()
    try:
        df = pd.read_sql(
            """SELECT asset_class, symbol, timeframe, source,
                      MIN(ts) AS min_ts, MAX(ts) AS max_ts, COUNT(*) AS rows
               FROM ohlcv
               GROUP BY asset_class, symbol, timeframe, source
               ORDER BY asset_class, symbol""",
            conn,
        )
    finally:
        conn.close()

    if not df.empty:
        df["oldest_date"] = pd.to_datetime(df["min_ts"], unit="ms", utc=True).dt.date
        df["newest_date"] = pd.to_datetime(df["max_ts"], unit="ms", utc=True).dt.date
        df["years_covered"] = ((df["max_ts"] - df["min_ts"]) / (1000 * 60 * 60 * 24 * 365.25)).round(1)
    return df

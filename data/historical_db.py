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

CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    asset_class TEXT NOT NULL,
    symbol TEXT NOT NULL,
    horizon_days INTEGER NOT NULL,
    last_price REAL NOT NULL,
    predicted_price REAL NOT NULL,
    direction TEXT NOT NULL,
    expected_change_pct REAL NOT NULL,
    model_mape_pct REAL,
    target_date TEXT NOT NULL,
    actual_price REAL,
    evaluated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_predictions_pending ON predictions (target_date, actual_price);

CREATE TABLE IF NOT EXISTS kpis (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    computed_at TEXT NOT NULL,
    asset_class TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    symbol TEXT NOT NULL,
    kpi_name TEXT NOT NULL,
    kpi_value REAL,
    kpi_unit TEXT,
    source TEXT
);
CREATE INDEX IF NOT EXISTS idx_kpis_lookup ON kpis (asset_class, symbol, kpi_name, computed_at);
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


def get_last_ts(asset_class: str, symbol: str, timeframe: str = "1d") -> int | None:
    """Último timestamp (ms) guardado para ese símbolo, o None si no hay datos aún."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT MAX(ts) FROM ohlcv WHERE asset_class=? AND symbol=? AND timeframe=?",
            (asset_class, symbol, timeframe),
        ).fetchone()
    finally:
        conn.close()
    return row[0] if row and row[0] is not None else None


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


def log_prediction(asset_class: str, symbol: str, horizon_days: int, last_price: float,
                    predicted_price: float, direction: str, expected_change_pct: float,
                    model_mape_pct: float | None, created_at: "pd.Timestamp" = None) -> int:
    """Guarda una predicción del modelo ML para poder comparar contra el precio real más adelante."""
    created = created_at if created_at is not None else pd.Timestamp.now("UTC")
    target = created + pd.Timedelta(days=horizon_days)

    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO predictions
               (created_at, asset_class, symbol, horizon_days, last_price, predicted_price,
                direction, expected_change_pct, model_mape_pct, target_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (created.isoformat(), asset_class, symbol, horizon_days, last_price, predicted_price,
             direction, expected_change_pct, model_mape_pct, target.date().isoformat()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_pending_predictions(as_of: "pd.Timestamp" = None) -> pd.DataFrame:
    """Predicciones cuyo target_date ya llegó pero todavía no tienen actual_price."""
    cutoff = (as_of if as_of is not None else pd.Timestamp.now("UTC")).date().isoformat()
    conn = get_connection()
    try:
        df = pd.read_sql(
            "SELECT * FROM predictions WHERE actual_price IS NULL AND target_date <= ?",
            conn, params=[cutoff],
        )
    finally:
        conn.close()
    return df


def fill_actual(prediction_id: int, actual_price: float) -> None:
    """Completa el precio real observado para una predicción ya vencida."""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE predictions SET actual_price=?, evaluated_at=? WHERE id=?",
            (actual_price, pd.Timestamp.now("UTC").isoformat(), prediction_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_predictions(asset_class: str | None = None, symbol: str | None = None) -> pd.DataFrame:
    """Todas las predicciones (evaluadas o no) de un símbolo, para graficar predicho vs. real."""
    conn = get_connection()
    try:
        query = "SELECT * FROM predictions WHERE 1=1"
        params: list = []
        if asset_class:
            query += " AND asset_class = ?"
            params.append(asset_class)
        if symbol:
            query += " AND symbol = ?"
            params.append(symbol)
        query += " ORDER BY created_at ASC"
        df = pd.read_sql(query, conn, params=params)
    finally:
        conn.close()
    return df


def predictions_kpis(asset_class: str | None = None) -> pd.DataFrame:
    """KPIs agregados por símbolo sobre predicciones ya evaluadas: error % promedio y acierto de dirección."""
    conn = get_connection()
    try:
        query = "SELECT * FROM predictions WHERE actual_price IS NOT NULL"
        params = []
        if asset_class:
            query += " AND asset_class = ?"
            params.append(asset_class)
        df = pd.read_sql(query, conn, params=params)
    finally:
        conn.close()

    if df.empty:
        return df

    df["abs_pct_error"] = ((df["predicted_price"] - df["actual_price"]).abs() / df["actual_price"]) * 100
    df["actual_direction"] = df.apply(
        lambda r: "bullish" if r["actual_price"] > r["last_price"] else "bearish", axis=1
    )
    df["direction_correct"] = df["direction"] == df["actual_direction"]

    summary = df.groupby(["asset_class", "symbol"]).agg(
        n_predictions=("id", "count"),
        avg_abs_pct_error=("abs_pct_error", "mean"),
        direction_accuracy_pct=("direction_correct", lambda s: round(s.mean() * 100, 1)),
    ).reset_index()
    summary["avg_abs_pct_error"] = summary["avg_abs_pct_error"].round(2)
    return summary


def save_kpis(rows: list[dict]) -> int:
    """Inserta un snapshot de KPIs (append-only, nunca actualiza filas viejas).
    Cada dict: {computed_at, asset_class, asset_type, symbol, kpi_name, kpi_value, kpi_unit, source}."""
    if not rows:
        return 0

    conn = get_connection()
    try:
        conn.executemany(
            """INSERT INTO kpis (computed_at, asset_class, asset_type, symbol, kpi_name, kpi_value, kpi_unit, source)
               VALUES (:computed_at, :asset_class, :asset_type, :symbol, :kpi_name, :kpi_value, :kpi_unit, :source)""",
            rows,
        )
        conn.commit()
    finally:
        conn.close()
    return len(rows)


def get_latest_kpis(asset_class: str, symbol: str) -> pd.DataFrame:
    """Último valor de cada kpi_name para un símbolo (el snapshot más reciente por KPI)."""
    conn = get_connection()
    try:
        df = pd.read_sql(
            """SELECT k.* FROM kpis k
               INNER JOIN (
                   SELECT kpi_name, MAX(computed_at) AS max_computed_at
                   FROM kpis WHERE asset_class=? AND symbol=?
                   GROUP BY kpi_name
               ) latest ON k.kpi_name = latest.kpi_name AND k.computed_at = latest.max_computed_at
               WHERE k.asset_class=? AND k.symbol=?
               ORDER BY k.kpi_name""",
            conn, params=[asset_class, symbol, asset_class, symbol],
        )
    finally:
        conn.close()
    return df


def get_kpi_history(asset_class: str, symbol: str, kpi_name: str) -> pd.DataFrame:
    """Serie de tiempo completa de un KPI puntual, para ver su evolución corrida a corrida."""
    conn = get_connection()
    try:
        df = pd.read_sql(
            """SELECT computed_at, kpi_value, kpi_unit, source FROM kpis
               WHERE asset_class=? AND symbol=? AND kpi_name=?
               ORDER BY computed_at ASC""",
            conn, params=[asset_class, symbol, kpi_name],
        )
    finally:
        conn.close()
    return df

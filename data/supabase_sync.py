"""Sincronización de la base histórica local (SQLite) hacia Supabase (Postgres).

SQLite sigue siendo la fuente de verdad local; este módulo empuja el contenido
de las tablas `ohlcv` y `predictions` a Supabase vía upsert idempotente, para
que el dashboard Next.js en Vercel pueda leerlas directo desde Postgres.
"""

import os
import psycopg2
import psycopg2.extras
import pandas as pd

from config import SUPABASE_DB_URL
from data.historical_db import get_connection as get_sqlite_connection

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ohlcv (
    asset_class TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    ts BIGINT NOT NULL,
    open DOUBLE PRECISION,
    high DOUBLE PRECISION,
    low DOUBLE PRECISION,
    close DOUBLE PRECISION,
    volume DOUBLE PRECISION,
    source TEXT,
    PRIMARY KEY (asset_class, symbol, timeframe, ts)
);
CREATE INDEX IF NOT EXISTS idx_ohlcv_lookup ON ohlcv (asset_class, symbol, timeframe, ts);

CREATE TABLE IF NOT EXISTS predictions (
    source_id INTEGER PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL,
    asset_class TEXT NOT NULL,
    symbol TEXT NOT NULL,
    horizon_days INTEGER NOT NULL,
    last_price DOUBLE PRECISION NOT NULL,
    predicted_price DOUBLE PRECISION NOT NULL,
    direction TEXT NOT NULL,
    expected_change_pct DOUBLE PRECISION NOT NULL,
    model_mape_pct DOUBLE PRECISION,
    target_date DATE NOT NULL,
    actual_price DOUBLE PRECISION,
    evaluated_at TIMESTAMPTZ
);

ALTER TABLE ohlcv ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "public read ohlcv" ON ohlcv;
CREATE POLICY "public read ohlcv" ON ohlcv FOR SELECT USING (true);

ALTER TABLE predictions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "public read predictions" ON predictions;
CREATE POLICY "public read predictions" ON predictions FOR SELECT USING (true);

CREATE TABLE IF NOT EXISTS kpis (
    id BIGINT PRIMARY KEY,
    computed_at TIMESTAMPTZ NOT NULL,
    asset_class TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    symbol TEXT NOT NULL,
    kpi_name TEXT NOT NULL,
    kpi_value DOUBLE PRECISION,
    kpi_unit TEXT,
    source TEXT
);
CREATE INDEX IF NOT EXISTS idx_kpis_lookup ON kpis (asset_class, symbol, kpi_name, computed_at);

ALTER TABLE kpis ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "public read kpis" ON kpis;
CREATE POLICY "public read kpis" ON kpis FOR SELECT USING (true);

CREATE OR REPLACE FUNCTION distinct_symbols()
RETURNS TABLE(asset_class text, symbol text) AS $$
    SELECT DISTINCT asset_class, symbol FROM ohlcv ORDER BY asset_class, symbol;
$$ LANGUAGE sql STABLE;

GRANT EXECUTE ON FUNCTION distinct_symbols() TO anon, authenticated;
"""


def get_pg_connection():
    if not SUPABASE_DB_URL:
        raise RuntimeError(
            "SUPABASE_DB_URL no está seteada. Corré: setx SUPABASE_DB_URL \"<connection string>\" "
            "y abrí una terminal/sesión nueva."
        )
    return psycopg2.connect(SUPABASE_DB_URL)


def init_schema() -> None:
    """Crea las tablas en Supabase si no existen. Seguro de llamar repetidamente."""
    conn = get_pg_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(_SCHEMA)
        conn.commit()
    finally:
        conn.close()


def sync_ohlcv() -> int:
    """Empuja todas las velas locales a Supabase vía upsert. Devuelve filas sincronizadas."""
    sqlite_conn = get_sqlite_connection()
    try:
        df = pd.read_sql(
            "SELECT asset_class, symbol, timeframe, ts, open, high, low, close, volume, source FROM ohlcv",
            sqlite_conn,
        )
    finally:
        sqlite_conn.close()

    if df.empty:
        return 0

    rows = list(df.itertuples(index=False, name=None))

    pg_conn = get_pg_connection()
    try:
        with pg_conn.cursor() as cur:
            psycopg2.extras.execute_values(
                cur,
                """INSERT INTO ohlcv (asset_class, symbol, timeframe, ts, open, high, low, close, volume, source)
                   VALUES %s
                   ON CONFLICT (asset_class, symbol, timeframe, ts) DO UPDATE SET
                       open=EXCLUDED.open, high=EXCLUDED.high, low=EXCLUDED.low,
                       close=EXCLUDED.close, volume=EXCLUDED.volume, source=EXCLUDED.source""",
                rows,
                page_size=1000,
            )
        pg_conn.commit()
    finally:
        pg_conn.close()
    return len(rows)


def sync_predictions() -> int:
    """Empuja todas las predicciones locales (id de SQLite como source_id) a Supabase."""
    sqlite_conn = get_sqlite_connection()
    try:
        df = pd.read_sql("SELECT * FROM predictions", sqlite_conn)
    finally:
        sqlite_conn.close()

    if df.empty:
        return 0

    cols = ["id", "created_at", "asset_class", "symbol", "horizon_days", "last_price",
            "predicted_price", "direction", "expected_change_pct", "model_mape_pct",
            "target_date", "actual_price", "evaluated_at"]
    rows = list(df[cols].itertuples(index=False, name=None))

    pg_conn = get_pg_connection()
    try:
        with pg_conn.cursor() as cur:
            psycopg2.extras.execute_values(
                cur,
                """INSERT INTO predictions (source_id, created_at, asset_class, symbol, horizon_days,
                       last_price, predicted_price, direction, expected_change_pct, model_mape_pct,
                       target_date, actual_price, evaluated_at)
                   VALUES %s
                   ON CONFLICT (source_id) DO UPDATE SET
                       actual_price=EXCLUDED.actual_price, evaluated_at=EXCLUDED.evaluated_at,
                       model_mape_pct=EXCLUDED.model_mape_pct""",
                rows,
                page_size=1000,
            )
        pg_conn.commit()
    finally:
        pg_conn.close()
    return len(rows)


def sync_kpis() -> int:
    """Empuja todos los snapshots de KPIs locales (id de SQLite como id) a Supabase.
    Append-only: ON CONFLICT DO NOTHING, ya que un snapshot nunca se modifica una vez escrito."""
    sqlite_conn = get_sqlite_connection()
    try:
        df = pd.read_sql(
            "SELECT id, computed_at, asset_class, asset_type, symbol, kpi_name, kpi_value, kpi_unit, source FROM kpis",
            sqlite_conn,
        )
    finally:
        sqlite_conn.close()

    if df.empty:
        return 0

    rows = list(df.itertuples(index=False, name=None))

    pg_conn = get_pg_connection()
    try:
        with pg_conn.cursor() as cur:
            psycopg2.extras.execute_values(
                cur,
                """INSERT INTO kpis (id, computed_at, asset_class, asset_type, symbol, kpi_name, kpi_value, kpi_unit, source)
                   VALUES %s
                   ON CONFLICT (id) DO NOTHING""",
                rows,
                page_size=1000,
            )
        pg_conn.commit()
    finally:
        pg_conn.close()
    return len(rows)

"""Puente trader-ia -> Supabase: riesgo, operaciones simuladas de los dos bots y decisiones de IA,
para verlos en el dashboard de FinancIA (web/). Upsert idempotente, como data/supabase_sync.py.

La credencial de escritura va en la variable de entorno SUPABASE_DB_URL, nunca en el código.
Uso: uv run python -m trader.bridges.supabase
"""
import os
from datetime import datetime, timezone

import psycopg

from ..db import connect

SCHEMA = """
CREATE TABLE IF NOT EXISTS trading_risk (
    computed_at TIMESTAMPTZ NOT NULL, symbol TEXT NOT NULL, metric TEXT NOT NULL, value DOUBLE PRECISION,
    PRIMARY KEY (computed_at, symbol, metric)
);
CREATE TABLE IF NOT EXISTS trading_trades (
    bot TEXT NOT NULL, trade_id INTEGER NOT NULL, pair TEXT NOT NULL, is_open BOOLEAN NOT NULL,
    open_date TIMESTAMPTZ, close_date TIMESTAMPTZ, stake_amount DOUBLE PRECISION,
    close_profit DOUBLE PRECISION, close_profit_abs DOUBLE PRECISION, exit_reason TEXT, enter_tag TEXT,
    PRIMARY KEY (bot, trade_id)
);
CREATE TABLE IF NOT EXISTS trading_ai_decisions (
    id BIGINT PRIMARY KEY, ts TIMESTAMPTZ NOT NULL, bot TEXT NOT NULL, symbol TEXT NOT NULL,
    model_name TEXT, allowed BOOLEAN NOT NULL, confidence DOUBLE PRECISION, reason TEXT
);

ALTER TABLE trading_risk ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "public read trading_risk" ON trading_risk;
CREATE POLICY "public read trading_risk" ON trading_risk FOR SELECT USING (true);
ALTER TABLE trading_trades ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "public read trading_trades" ON trading_trades;
CREATE POLICY "public read trading_trades" ON trading_trades FOR SELECT USING (true);
ALTER TABLE trading_ai_decisions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "public read trading_ai_decisions" ON trading_ai_decisions;
CREATE POLICY "public read trading_ai_decisions" ON trading_ai_decisions FOR SELECT USING (true);
"""

TRADE_COLS = ("id, pair, is_open, open_date, close_date, stake_amount, close_profit, close_profit_abs, "
              "exit_reason, enter_tag")


def risk_rows(ts: str, var_report: list[tuple], weights: list[tuple]) -> list[tuple]:
    rows = []
    for sym, vol, var95, cvar95 in var_report:
        rows += [(ts, sym, "vol_annual", vol), (ts, sym, "var95_1d", var95), (ts, sym, "cvar95_1d", cvar95)]
    rows += [(ts, sym, f"weight_{method}", w) for method, sym, w in weights]
    return rows


def trade_rows(bot: str, trades: list[tuple]) -> list[tuple]:
    return [(bot, *t) for t in trades]


def collect(local) -> tuple[list, list, list]:
    ts = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0).isoformat()
    with local.cursor() as cur:
        cur.execute("SELECT symbol, vol_annual, var95_hist, cvar95_hist FROM risk.var_report(365)")
        var_report = cur.fetchall()
        cur.execute("SELECT method, symbol, weight FROM portfolio.target_weights "
                    "WHERE ts = (SELECT max(ts) FROM portfolio.target_weights)")
        weights = cur.fetchall()
        trades = []
        for bot in ("bot_baseline", "bot_ai"):
            cur.execute("SELECT to_regclass(%s)", (f"{bot}.trades",))
            if cur.fetchone()[0]:  # Freqtrade crea la tabla al arrancar cada bot
                cur.execute(f"SELECT {TRADE_COLS} FROM {bot}.trades")
                trades += trade_rows(bot, cur.fetchall())
        cur.execute("SELECT id, ts, bot, symbol, model_name, allowed, confidence, reason FROM model.ai_decisions")
        decisions = cur.fetchall()
    return risk_rows(ts, var_report, weights), trades, decisions


def main() -> None:
    url = os.getenv("SUPABASE_DB_URL")
    if not url:
        raise SystemExit("SUPABASE_DB_URL no está definida (credencial de escritura: solo como variable de entorno)")
    local = connect()
    if local is None:
        raise SystemExit("PostgreSQL local no disponible")
    with local:
        risk, trades, decisions = collect(local)
    with psycopg.connect(url) as remote, remote.cursor() as cur:
        cur.execute(SCHEMA)
        cur.executemany("INSERT INTO trading_risk VALUES (%s,%s,%s,%s) "
                        "ON CONFLICT (computed_at, symbol, metric) DO UPDATE SET value = EXCLUDED.value", risk)
        cur.executemany("INSERT INTO trading_trades VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                        "ON CONFLICT (bot, trade_id) DO UPDATE SET is_open = EXCLUDED.is_open, "
                        "close_date = EXCLUDED.close_date, close_profit = EXCLUDED.close_profit, "
                        "close_profit_abs = EXCLUDED.close_profit_abs, exit_reason = EXCLUDED.exit_reason", trades)
        cur.executemany("INSERT INTO trading_ai_decisions VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
                        "ON CONFLICT (id) DO NOTHING", decisions)
    print(f"Supabase: {len(risk)} métricas de riesgo, {len(trades)} operaciones, {len(decisions)} decisiones de IA")


if __name__ == "__main__":
    main()

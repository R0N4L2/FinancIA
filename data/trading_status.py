"""Estado del trading simulado de trading/trader-ia, en solo lectura, para el agente de FinancIA.

Lee del PostgreSQL local: los dos bots del A/B (sin IA / con IA), el riesgo (VaR, CVaR, volatilidad),
los pesos de cartera, el VaR Monte Carlo y las últimas decisiones de IA y del comité.
La conexión se abre en modo solo lectura: el agente no puede crear ni modificar órdenes.
"""

import psycopg2

from config import TRADER_DB_DSN

BOTS = ("bot_baseline", "bot_ai")  # esquemas fijos de Freqtrade; nunca vienen del usuario


def summarize_bot(open_count: int, closed: list[tuple[float, float]]) -> dict:
    """closed: [(close_profit ratio, close_profit_abs USDT), ...]"""
    wins = sum(1 for ratio, _ in closed if ratio is not None and ratio > 0)
    return {
        "open_trades": open_count,
        "closed_trades": len(closed),
        "realized_pnl_usdt": round(sum(abs_ or 0.0 for _, abs_ in closed), 2),
        "win_rate_pct": round(wins / len(closed) * 100, 1) if closed else None,
    }


def _bot(cur, bot: str, symbol: str | None) -> dict:
    cur.execute("SELECT to_regclass(%s)", (f"{bot}.trades",))
    if cur.fetchone()[0] is None:
        return {"status": "sin arrancar"}
    where, params = ("AND pair = %s", [symbol]) if symbol else ("", [])
    cur.execute(f"SELECT count(*) FROM {bot}.trades WHERE is_open {where}", params)
    open_count = cur.fetchone()[0]
    cur.execute(f"SELECT close_profit, close_profit_abs FROM {bot}.trades WHERE NOT is_open {where}", params)
    summary = summarize_bot(open_count, cur.fetchall())
    cur.execute(f"SELECT pair, open_date, close_date, round(close_profit::numeric * 100, 2)::float8, exit_reason "
                f"FROM {bot}.trades WHERE NOT is_open {where} ORDER BY close_date DESC LIMIT 5", params)
    summary["last_closed"] = [dict(zip(("pair", "open", "close", "profit_pct", "exit_reason"), r))
                              for r in cur.fetchall()]
    return summary


def _rows(cur, sql: str, params: list, keys: tuple[str, ...]) -> list[dict]:
    cur.execute(sql, params)
    return [dict(zip(keys, r)) for r in cur.fetchall()]


def get_trading_status(symbol: str | None = None) -> dict:
    conn = psycopg2.connect(TRADER_DB_DSN, connect_timeout=3)
    conn.set_session(readonly=True)
    try:
        with conn.cursor() as cur:
            sym_filter = "WHERE symbol = %s" if symbol else ""
            sym_params = [symbol] if symbol else []
            return {
                "mode": "simulación (dry-run): no hay dinero real",
                "symbol": symbol,
                "bots": {bot: _bot(cur, bot, symbol) for bot in BOTS},
                "risk": _rows(cur, f"SELECT symbol, round(vol_annual::numeric, 4)::float8, round(var95_hist::numeric, 4)::float8, "
                                   f"round(cvar95_hist::numeric, 4)::float8 FROM risk.var_report(365) {sym_filter} "
                                   f"ORDER BY symbol", sym_params,
                              ("symbol", "vol_annual", "var95_1d", "cvar95_1d")),
                "portfolio_weights": _rows(cur, "SELECT method, symbol, round(weight::numeric, 4)::float8 "
                                                "FROM portfolio.target_weights WHERE ts = "
                                                "(SELECT max(ts) FROM portfolio.target_weights) ORDER BY method, symbol",
                                           [], ("method", "symbol", "weight")),
                "portfolio_mc_var": _rows(cur, "SELECT DISTINCT ON (scope, horizon_days) scope, horizon_days, var95, "
                                               "cvar95, ts FROM risk.mc_var ORDER BY scope, horizon_days, ts DESC",
                                          [], ("scope", "horizon_days", "var95", "cvar95", "ts")),
                "ai_decisions": _rows(cur, f"SELECT ts, bot, symbol, model_name, allowed, round(confidence::numeric, 3)::float8, "
                                           f"reason FROM model.ai_decisions {sym_filter} ORDER BY ts DESC LIMIT 10",
                                      sym_params, ("ts", "bot", "symbol", "model", "allowed", "net_vote", "reason")),
                "committee": _rows(cur, f"SELECT DISTINCT ON (source, symbol) source, symbol, action, "
                                        f"round(confidence::numeric, 3)::float8, ts FROM model.committee_views {sym_filter} "
                                        f"ORDER BY source, symbol, ts DESC", sym_params,
                                   ("source", "symbol", "action", "vote", "ts")),
            }
    finally:
        conn.close()

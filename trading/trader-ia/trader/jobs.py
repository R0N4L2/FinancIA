"""Trabajos periódicos: cargar velas nuevas, recalcular riesgo y cartera.

Uso:
    uv run python -m trader.jobs risk      # GARCH, Monte Carlo VaR y pesos de cartera
"""
import json
import sys
from datetime import datetime, timezone

from .db import ROOT, connect, load_closes
from .risk_models import garch_fit, log_returns, monte_carlo_var, portfolio_weights

SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"]
RISK_FILE = ROOT / "user_data" / "risk_latest.json"


def run_risk(lookback_days: int = 730) -> dict:
    conn = connect()
    closes = load_closes(SYMBOLS, "1d", conn).iloc[-lookback_days:].dropna()
    rets = log_returns(closes)
    weights = portfolio_weights(closes.iloc[-365:])

    result = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "weights": weights,
              "garch_sigma_daily": {s: round(garch_fit(rets[s])[0], 5) for s in SYMBOLS},
              "mc_var": {}}
    for method, w in weights.items():
        for h in (1, 7):
            mc = monte_carlo_var(rets, w, horizon_days=h)
            result["mc_var"][f"portfolio:{method}:{h}d"] = {k: round(v, 5) for k, v in mc.items() if k != "garch_sigma_daily"}

    RISK_FILE.write_text(json.dumps(result, indent=2))  # respaldo que lee la estrategia si no hay DB
    if conn is not None:
        _save(conn, result)
        conn.close()
    return result


def _save(conn, r: dict) -> None:
    ts = r["ts"]
    with conn.cursor() as cur:
        for method, w in r["weights"].items():
            for sym, weight in w.items():
                cur.execute("INSERT INTO portfolio.target_weights (ts, method, symbol, weight) VALUES (%s,%s,%s,%s)",
                            (ts, method, sym, weight))
        for sym, sigma in r["garch_sigma_daily"].items():
            cur.execute("INSERT INTO model.volatility_forecasts VALUES ('garch11_t', %s, %s, %s) "
                        "ON CONFLICT DO NOTHING", (sym, ts, sigma))
        for scope, v in r["mc_var"].items():
            _, method, h = scope.split(":")
            cur.execute("INSERT INTO risk.mc_var (ts, scope, horizon_days, simulations, var95, var99, cvar95) "
                        "VALUES (%s,%s,%s,20000,%s,%s,%s)",
                        (ts, f"portfolio:{method}", int(h[:-1]), v["var95"], v["var99"], v["cvar95"]))
    conn.commit()


if __name__ == "__main__":
    if sys.argv[1:] == ["risk"]:
        print(json.dumps(run_risk(), indent=2))
    else:
        print(__doc__)

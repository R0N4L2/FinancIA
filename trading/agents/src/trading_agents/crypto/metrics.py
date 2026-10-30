"""Métricas de rendimiento de la cartera simulada frente a comprar y mantener BTC."""
import math
from datetime import datetime
from statistics import mean, median, pstdev


def performance(state: dict) -> dict:
    hist = state["equity_history"]
    if len(hist) < 2:
        return {"cycles": len(hist), "note": "Hacen falta al menos 2 ciclos para calcular métricas"}

    eq = [h["equity"] for h in hist]
    start = state["initial_cash"]
    peak, max_dd = eq[0], 0.0
    for x in eq:
        peak = max(peak, x)
        max_dd = max(max_dd, 1 - x / peak)

    rets = [eq[i] / eq[i - 1] - 1 for i in range(1, len(eq))]
    times = [datetime.fromisoformat(h["time"]) for h in hist]
    step = median((times[i] - times[i - 1]).total_seconds() for i in range(1, len(times))) or 1
    periods_per_year = 365 * 24 * 3600 / step
    sd = pstdev(rets)
    sharpe = mean(rets) / sd * math.sqrt(periods_per_year) if sd > 0 else None

    bench = [h["benchmark"] for h in hist if h.get("benchmark")]
    sells = [f for f in state["fills"] if f["side"] == "SELL" and f["pnl"] is not None]

    return {
        "cycles": len(hist),
        "equity": round(eq[-1], 2),
        "return_pct": round((eq[-1] / start - 1) * 100, 2),
        "btc_buy_and_hold_pct": round((bench[-1] / bench[0] - 1) * 100, 2) if len(bench) >= 2 else None,
        "max_drawdown_pct": round(max_dd * 100, 2),
        "sharpe_annualized": round(sharpe, 2) if sharpe is not None else None,
        "closed_trades": len(sells),
        "win_rate_pct": round(100 * sum(f["pnl"] > 0 for f in sells) / len(sells), 1) if sells else None,
        "fees_paid": round(sum(f["fee"] for f in state["fills"]), 2),
    }

"""Capa de riesgo determinista: la última palabra antes de abrir una operación.

Aquí no interviene ningún modelo de IA. Solo reglas fijas sobre números que ya están calculados:
pesos de cartera y VaR Monte Carlo (de `trader.jobs risk`), exposición abierta, pérdida del día
y deslizamiento estimado en el libro de órdenes. Ante cualquier dato inválido, se bloquea.
"""
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from .db import connect
from .jobs import RISK_FILE


@dataclass(frozen=True)
class RiskLimits:
    max_exposure_pct: float = 0.30   # capital invertido máximo sobre el equity
    max_daily_loss_pct: float = 0.02  # pérdida realizada del día que congela nuevas entradas
    var_budget_1d: float = 0.01       # VaR95 diario máximo de la cartera, como fracción del equity
    max_slippage_pct: float = 0.005   # impacto en precio máximo de la orden
    method: str = "hrp"               # pesos de cartera: hrp | inverse_vol | min_variance


def is_fresh(snapshot: dict | None, now: datetime, max_age_hours: float) -> bool:
    try:
        return now - datetime.fromisoformat(snapshot["ts"]) <= timedelta(hours=max_age_hours)
    except (TypeError, KeyError, ValueError):
        return False


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def position_stake(pair: str, equity: float, proposed: float, snapshot: dict | None, limits: RiskLimits,
                   allow_missing: bool = False) -> float:
    """Tamaño de la operación: peso de cartera del par, recortado si el VaR supera el presupuesto.

    Sin snapshot solo se usa el tamaño propuesto si `allow_missing` (backtest); en vivo, 0 = no operar.
    Cualquier peso o VaR ausente, no finito o fuera de rango también da 0.
    """
    if snapshot is None:
        return proposed if allow_missing else 0.0
    weight = snapshot.get("weights", {}).get(limits.method, {}).get(pair)
    var95 = snapshot.get("mc_var", {}).get(f"portfolio:{limits.method}:1d", {}).get("var95")
    if not (_finite(weight) and 0.0 <= weight <= 1.0 and _finite(var95) and var95 > 0):
        return 0.0
    scale = min(1.0, limits.var_budget_1d / (limits.max_exposure_pct * var95))
    return min(proposed, equity * limits.max_exposure_pct * weight * scale)


def estimate_slippage(asks: list[list[float]], amount_quote: float) -> float:
    """Impacto en precio de comprar `amount_quote` recorriendo los niveles [precio, cantidad] del libro."""
    if not asks:
        return math.inf
    best, remaining, units = asks[0][0], amount_quote, 0.0
    for price, qty in asks:
        take = min(remaining, price * qty)
        units += take / price
        remaining -= take
        if remaining <= 1e-9:
            return (amount_quote / units) / best - 1
    return math.inf


def check_entry(stake: float, equity: float, open_exposure: float, daily_pnl_pct: float,
                slippage_pct: float | None, limits: RiskLimits) -> tuple[bool, str]:
    nums = (stake, equity, open_exposure, daily_pnl_pct)
    if not all(_finite(x) for x in nums) or equity <= 0:
        return False, "dato de riesgo inválido"
    if stake <= 0:
        return False, "tamaño nulo tras el control de riesgo"
    if (open_exposure + stake) / equity > limits.max_exposure_pct:
        return False, f"exposición {(open_exposure + stake) / equity:.1%} > {limits.max_exposure_pct:.0%}"
    if daily_pnl_pct <= -limits.max_daily_loss_pct:
        return False, f"pérdida diaria {daily_pnl_pct:.2%} alcanza el límite"
    if slippage_pct is not None and not (_finite(slippage_pct) and slippage_pct <= limits.max_slippage_pct):
        return False, f"deslizamiento estimado {slippage_pct} > {limits.max_slippage_pct:.2%}"
    return True, "ok"


def load_snapshot(method: str) -> dict | None:
    """Último cálculo de riesgo: primero PostgreSQL, si no el JSON de respaldo."""
    conn = connect()
    if conn is not None:
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT ts, symbol, weight FROM portfolio.target_weights WHERE method = %s "
                            "AND ts = (SELECT max(ts) FROM portfolio.target_weights WHERE method = %s)",
                            (method, method))
                rows = cur.fetchall()
                cur.execute("SELECT var95, var99, cvar95 FROM risk.mc_var WHERE scope = %s AND horizon_days = 1 "
                            "ORDER BY ts DESC LIMIT 1", (f"portfolio:{method}",))
                var = cur.fetchone()
            if rows and var:
                return {"ts": rows[0][0].isoformat(),
                        "weights": {method: {sym: w for _, sym, w in rows}},
                        "mc_var": {f"portfolio:{method}:1d": dict(zip(("var95", "var99", "cvar95"), var))}}
        except Exception:
            pass
        finally:
            conn.close()
    try:
        return json.loads(RISK_FILE.read_text())
    except (OSError, ValueError):
        return None

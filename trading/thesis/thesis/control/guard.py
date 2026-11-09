"""Guard: política determinista sobre un borrador. Si falla, la tesis no llega al revisor (ni gasta en él).

Complementa a enforce_limits (geometría y tamaño): aquí van confianza mínima, beneficio/riesgo, esperanza, exposición
total, duplicados, ritmo y que el precio siga cerca de la entrada. Los umbrales viven en código, no en el prompt.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    min_confidence: float = 0.55
    min_reward_risk: float = 1.5
    max_total_exposure: float = 0.30   # suma de tamaños de las tesis activas, fracción del capital paper
    max_per_24h: int = 5               # tesis que pasan el guard en 24 h
    max_entry_drift: float = 0.01      # el precio no puede haberse alejado más de un 1 % de la entrada
    max_risk_pct: float = 0.01


def check(t: dict, ctx: dict, policy: Policy = Policy()) -> list[str]:
    """Devuelve los motivos de rechazo; lista vacía = pasa."""
    reasons = []
    if t["status"] != "draft":
        reasons.append(f"la tesis no está en borrador (está en {t['status']})")
    if t["expires_at"] <= ctx["now"]:
        reasons.append("la tesis ha caducado")
    if ctx["research_status"] != "sufficient":
        reasons.append(f"la investigación asociada no es suficiente ({ctx['research_status']})")
    entry, stop, tp, conf = t["entry"], t["stop"], t["take_profit"], t["confidence"]
    if conf < policy.min_confidence:
        reasons.append(f"confianza {conf:.0%} por debajo del mínimo ({policy.min_confidence:.0%})")
    rr = (tp - entry) / (entry - stop) if tp and entry > stop else 0.0
    if rr < policy.min_reward_risk - 1e-9:
        reasons.append(f"beneficio/riesgo {rr:.2f} por debajo de {policy.min_reward_risk}")
    if conf * rr - (1 - conf) <= 0:
        reasons.append(f"esperanza negativa: con {conf:.0%} de acierto y {rr:.2f} de beneficio/riesgo se pierde")
    if (t.get("risk_pct") or 0) > policy.max_risk_pct + 1e-12:
        reasons.append(f"riesgo {t['risk_pct']:.2%} por encima del {policy.max_risk_pct:.0%}")
    if t["symbol"] in ctx["active_symbols"]:
        reasons.append(f"ya hay una tesis activa de {t['symbol']}")
    if ctx["exposure"] + t["size_pct"] > policy.max_total_exposure + 1e-12:
        reasons.append(f"la exposición total quedaría en {ctx['exposure'] + t['size_pct']:.0%} "
                       f"(máx. {policy.max_total_exposure:.0%})")
    if ctx["recent_count"] >= policy.max_per_24h:
        reasons.append(f"ya pasaron el guard {ctx['recent_count']} tesis en 24 h (máx. {policy.max_per_24h})")
    sig = ctx["signals"]
    if sig.get("stale"):
        reasons.append("los precios están caducados: no se puede comprobar la entrada")
    elif abs(sig["price"] / entry - 1) > policy.max_entry_drift:
        reasons.append(f"el precio se ha movido a {sig['price']:g}, más de un {policy.max_entry_drift:.0%} "
                       f"de la entrada ({entry:g})")
    return reasons

"""Límites de una tesis, en código y después del modelo: geometría válida y tamaño acotado (como enforce_limits).

Solo compra spot. Rechaza lo que no puede ser una tesis válida; recorta el tamaño a la posición máxima y al riesgo
máximo (pérdida si salta el stop). La política (confianza mínima, relación beneficio/riesgo, exposición) es del guard.
"""
import math
from dataclasses import dataclass, replace

MAX_ENTRY_DEVIATION = 0.01   # la entrada no puede alejarse más de un 1 % del precio actual
MAX_STOP_DISTANCE = 0.15     # un stop a más de un 15 % no es un stop
MIN_STOP_ATR = 0.5           # ni a menos de medio ATR de 1h: lo sacaría el ruido
MIN_STOP_DISTANCE = 0.002    # y nunca a menos de un 0,2 %, aunque el ATR sea 0 (datos planos o sin liquidez)


@dataclass(frozen=True)
class Proposal:
    symbol: str
    entry: float
    stop: float
    take_profit: float
    size_pct: float              # fracción del capital paper
    horizon_hours: int
    confidence: float
    rationale: str
    invalidation: str            # qué haría falsa la tesis
    evidence_refs: list[str]

    @property
    def stop_distance(self) -> float:
        return (self.entry - self.stop) / self.entry

    @property
    def risk_pct(self) -> float:
        return self.size_pct * self.stop_distance

    def to_dict(self) -> dict:
        return {**self.__dict__, "risk_pct": self.risk_pct}


def _finite(*values) -> bool:
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in values)


def enforce_limits(p: Proposal, signals: dict, max_position_pct: float, max_risk_pct: float):
    """Devuelve (propuesta ajustada o None, notas). Las notas explican cada rechazo o recorte."""
    if signals.get("stale"):
        return None, ["los precios están caducados: no se propone nada sobre datos viejos"]
    if p.symbol != signals.get("symbol"):
        return None, [f"el activo {p.symbol} no coincide con las señales ({signals.get('symbol')})"]
    if not _finite(p.entry, p.stop, p.take_profit, p.size_pct, p.confidence) or min(p.entry, p.stop) <= 0:
        return None, ["entrada, stop, objetivo, tamaño y confianza deben ser un número finito positivo"]
    errors = []
    price, atr1h = signals["price"], (signals.get("1h") or {}).get("atr14")
    if not p.stop < p.entry:
        errors.append("el stop debe estar por debajo de la entrada (solo compra spot)")
    if not p.take_profit > p.entry:
        errors.append("el objetivo debe estar por encima de la entrada")
    if abs(p.entry / price - 1) > MAX_ENTRY_DEVIATION:
        errors.append(f"la entrada se aleja más de un {MAX_ENTRY_DEVIATION:.0%} del precio actual ({price:g})")
    if p.stop < p.entry and p.stop_distance > MAX_STOP_DISTANCE:
        errors.append(f"el stop está a más de un {MAX_STOP_DISTANCE:.0%} de la entrada")
    if p.stop < p.entry and atr1h and p.entry - p.stop < MIN_STOP_ATR * atr1h:
        errors.append(f"el stop está a menos de {MIN_STOP_ATR} ATR de 1h ({atr1h:g}): lo sacaría el ruido")
    elif p.stop < p.entry and p.stop_distance < MIN_STOP_DISTANCE:
        errors.append(f"el stop está a menos de un {MIN_STOP_DISTANCE:.1%} de la entrada")
    if not 0 <= p.confidence <= 1:
        errors.append("la confianza debe estar entre 0 y 1")
    if not (isinstance(p.horizon_hours, int) and 1 <= p.horizon_hours <= 720):
        errors.append("el horizonte debe estar entre 1 y 720 horas")
    if not p.evidence_refs:
        errors.append("una tesis sin evidencia citada no vale")
    if errors or p.size_pct <= 0:
        return None, errors or ["el tamaño debe ser positivo"]
    # (1 - 1e-9): que el redondeo de coma flotante nunca deje el riesgo una millonésima por encima del techo
    size = min(p.size_pct, max_position_pct, max_risk_pct / p.stop_distance * (1 - 1e-9))
    notes = []
    if size < p.size_pct:
        notes.append(f"tamaño recortado de {p.size_pct:.2%} a {size:.2%} (máx. posición {max_position_pct:.0%}, "
                     f"máx. riesgo {max_risk_pct:.1%} con el stop a {p.stop_distance:.2%})")
    return replace(p, size_pct=size), notes

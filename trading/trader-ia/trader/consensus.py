"""Consenso ponderado de votos de IA para el bot con IA. Determinista: no llama a ningún modelo.

Cada fuente (filtro local, comité de Claude, predictor...) emite un voto en [-1, 1].
- Un voto de -1 es un veto: la compra se aborta pase lo que pase.
- Si falta una fuente obligatoria (falló o superó su tiempo), no se opera.
- Votos fuera de rango, no finitos o de fuentes desconocidas se descartan.
- `gates`: umbral mínimo por fuente (un filtro calibrado): si su voto queda por debajo, no se opera.
- Se compra si la media ponderada de los votos válidos supera `min_net`.
La capa de riesgo (`risk_gate`) se aplica después y tiene la última palabra.
"""
import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Vote:
    source: str
    score: float
    reason: str = ""


@dataclass(frozen=True)
class Decision:
    allow: bool
    net: float
    reason: str
    dropped: tuple[str, ...] = field(default_factory=tuple)


def aggregate(votes: list[Vote], weights: dict[str, float], required: set[str], min_net: float = 0.0,
              gates: dict[str, float] | None = None) -> Decision:
    valid, dropped = [], []
    for v in votes:
        ok = (weights.get(v.source, -1) >= 0 and isinstance(v.score, (int, float))
              and math.isfinite(v.score) and -1.0 <= v.score <= 1.0)
        (valid if ok else dropped).append(v if ok else v.source)

    for v in valid:
        if v.score <= -1.0 and weights[v.source] > 0:
            return Decision(False, -1.0, f"veto de {v.source}: {v.reason}".strip(), tuple(dropped))

    missing = required - {v.source for v in valid}
    if missing:
        return Decision(False, 0.0, "falta voto obligatorio: " + ", ".join(sorted(missing)), tuple(dropped))

    for v in valid:
        threshold = (gates or {}).get(v.source)
        if threshold is not None and v.score < threshold:
            return Decision(False, v.score, f"{v.source} {v.score:+.2f} bajo su umbral {threshold:+.2f}",
                            tuple(dropped))

    total = sum(weights[v.source] for v in valid)
    if total <= 0:
        return Decision(False, 0.0, "sin votos con peso", tuple(dropped))
    net = sum(v.score * weights[v.source] for v in valid) / total
    allow = net > min_net
    return Decision(allow, net, f"consenso {net:+.2f} {'>' if allow else '<='} {min_net:+.2f}", tuple(dropped))


# ── votos de FinancIA ──

MIN_EVALUATED = 30  # predicciones evaluadas necesarias antes de dar peso a una fuente


def accuracy_weight(n_evaluated: int, direction_accuracy_pct) -> float:
    """Peso ganado por acierto medido: 0 hasta MIN_EVALUATED o si no supera a una moneda; 1 con 100% de acierto."""
    if not isinstance(direction_accuracy_pct, (int, float)) or not math.isfinite(direction_accuracy_pct):
        return 0.0
    if n_evaluated < MIN_EVALUATED:
        return 0.0
    return min(1.0, max(0.0, (direction_accuracy_pct / 100 - 0.5) * 2))


def predictor_vote(expected_change_pct) -> Vote | None:
    """Predicción a 7 días de FinancIA -> voto: ±10% esperado = ±1, acotado a (-1, 1] para no vetar."""
    if (not isinstance(expected_change_pct, (int, float)) or isinstance(expected_change_pct, bool)
            or not math.isfinite(expected_change_pct)):
        return None
    score = max(-0.999, min(1.0, expected_change_pct / 10))
    return Vote("financia_predictor", score, f"cambio esperado {expected_change_pct:+.1f}% a 7 días")

"""Consenso ponderado de votos de IA para el bot con IA. Determinista: no llama a ningún modelo.

Cada fuente (filtro local, comité de Claude, predictor...) emite un voto en [-1, 1].
- Un voto de -1 es un veto: la compra se aborta pase lo que pase.
- Si falta una fuente obligatoria (falló o superó su tiempo), no se opera.
- Votos fuera de rango, no finitos o de fuentes desconocidas se descartan.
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


def aggregate(votes: list[Vote], weights: dict[str, float], required: set[str], min_net: float = 0.0) -> Decision:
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

    total = sum(weights[v.source] for v in valid)
    if total <= 0:
        return Decision(False, 0.0, "sin votos con peso", tuple(dropped))
    net = sum(v.score * weights[v.source] for v in valid) / total
    allow = net > min_net
    return Decision(allow, net, f"consenso {net:+.2f} {'>' if allow else '<='} {min_net:+.2f}", tuple(dropped))

"""Evidencia recuperada y su calificación. Decide el código: el modelo que investiga no juzga su propio trabajo."""
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

_REF = re.compile(r"\[([NMC]\d+)\]")


@dataclass(frozen=True)
class Evidence:
    ref: str                       # N1 (noticia), M1 (macro), C1 (velas): lo que cita el modelo
    kind: str                      # news | macro | market
    source: str
    observed_at: datetime | None
    summary: str
    score: float | None = None     # relevancia de la búsqueda híbrida (solo noticias)
    stale: bool = False            # dato caducado: se muestra, pero no cuenta como evidencia
    link: str | None = None

    def to_dict(self) -> dict:
        return {"ref": self.ref, "kind": self.kind, "source": self.source, "summary": self.summary,
                "observed_at": self.observed_at.isoformat() if self.observed_at else None,
                "score": self.score, "stale": self.stale, "link": self.link}


@dataclass(frozen=True)
class Criteria:
    min_score: float = 0.33        # calibrado con la base real: relevantes 0,34-0,45; ruido ~0,25
    min_news: int = 2
    min_sources: int = 2
    max_news_age: timedelta = timedelta(days=7)
    require_market: bool = True    # una tesis necesita precio/velas actuales


@dataclass(frozen=True)
class Grade:
    sufficient: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)


def grade(evidence, criteria: Criteria, now: datetime) -> Grade:
    items = [e for e in evidence if not e.stale]
    relevant = [e for e in items if e.kind == "news" and (e.score or 0) >= criteria.min_score
                and e.observed_at and now - e.observed_at <= criteria.max_news_age]
    reasons = []
    if len(relevant) < criteria.min_news:
        reasons.append(f"la respuesta se apoya en solo {len(relevant)} noticias relevantes y recientes (puntuación ≥ {criteria.min_score}, "
                       f"últimos {criteria.max_news_age.days} días); hacen falta {criteria.min_news}")
    if len({e.source for e in relevant}) < criteria.min_sources:
        reasons.append(f"las noticias relevantes vienen de menos de {criteria.min_sources} fuentes distintas")
    if criteria.require_market and not any(e.kind == "market" for e in items):
        reasons.append("falta el estado actual del mercado (velas no caducadas del activo, citadas)")
    return Grade(not reasons, tuple(reasons))


def cited_refs(answer: str) -> list[str]:
    return list(dict.fromkeys(_REF.findall(answer)))

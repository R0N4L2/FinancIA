"""Configuración del agente de tesis. Solo paper: no hay ningún camino a dinero real."""
import math
import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    analyst_model: str            # investiga y redacta la tesis
    reviewer_model: str           # revisor independiente: nunca el mismo modelo que el analista
    db_dsn: str                   # PostgreSQL local (socket, sin contraseña)
    phoenix_endpoint: str | None  # OpenTelemetry -> Phoenix; None = trazas desactivadas
    ttl_hours: float              # una tesis sin confirmar caduca a las N horas
    max_position_pct: float       # tamaño máximo de una posición, fracción del capital paper
    max_risk_pct: float           # pérdida máxima si salta el stop, fracción del capital paper
    research_max_rounds: int      # rondas de investigación (reformulaciones) antes de rendirse
    research_max_tool_calls: int  # llamadas a herramientas por investigación: acota el coste


def _num(name: str, default: str, low: float, high: float) -> float:
    raw = os.getenv(name, default)
    try:
        value = float(raw)
    except ValueError:
        raise SystemExit(f"{name}={raw!r} no es un número") from None
    if not (math.isfinite(value) and low < value <= high):
        raise SystemExit(f"{name}={value} fuera de rango ({low}, {high}]")
    return value


def load_settings() -> Settings:
    load_dotenv()
    if os.getenv("TRADING_MODE", "paper").strip().lower() != "paper":
        raise SystemExit("TRADING_MODE debe ser 'paper'. El agente de tesis no opera con dinero real.")
    analyst = os.getenv("THESIS_ANALYST_MODEL", "claude-sonnet-5-5")
    reviewer = os.getenv("THESIS_REVIEWER_MODEL", "claude-opus-5-5")
    if analyst == reviewer:
        raise SystemExit("El modelo revisor debe ser distinto del analista: quien investiga no valida su propio trabajo.")
    return Settings(
        analyst_model=analyst,
        reviewer_model=reviewer,
        db_dsn=os.getenv("TRADER_DB_DSN", "dbname=trader_ia"),
        phoenix_endpoint=os.getenv("PHOENIX_ENDPOINT") or None,
        ttl_hours=_num("THESIS_TTL_HOURS", "2", 0, 48),
        max_position_pct=_num("THESIS_MAX_POSITION_PCT", "0.10", 0, 0.10),
        max_risk_pct=_num("THESIS_MAX_RISK_PCT", "0.01", 0, 0.01),
        research_max_rounds=int(_num("THESIS_RESEARCH_MAX_ROUNDS", "3", 0, 5)),
        research_max_tool_calls=int(_num("THESIS_RESEARCH_MAX_TOOL_CALLS", "10", 0, 20)),
    )

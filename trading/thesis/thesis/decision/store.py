"""Guarda tesis como borrador (draft) en thesis.theses. Nada aquí ejecuta ni confirma: eso es de las fases 5 y 6."""
import re
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

_IDENT = re.compile(r"[a-z_][a-z0-9_]*")


def _schema(schema: str) -> str:
    if not _IDENT.fullmatch(schema):
        raise ValueError(f"esquema no válido: {schema}")
    return schema


def save_draft(conn, decision, research_id: int | None, research, signals: dict, ttl_hours: float,
               now: datetime | None = None, schema: str = "thesis") -> int:
    p = decision.proposal
    if decision.status != "draft" or p is None:
        raise ValueError("solo se guardan tesis en estado draft")
    refs = set(p.evidence_refs)
    evidence = [e for e in research.evidence if e.get("ref") in refs]   # solo la evidencia en la que se apoya
    with conn.cursor() as cur:
        cur.execute(
            # la hora de creación la pone la base de datos (el trigger no acepta otra); la caducidad, relativa a ella
            f"INSERT INTO {_schema(schema)}.theses (expires_at, symbol, entry, stop, take_profit, size_pct, "
            "horizon_hours, confidence, rationale, evidence, analyst_model, trace_id, research_id, signals, "
            "invalidation, risk_pct) VALUES (now() + %s * interval '1 hour', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
            "%s, %s, %s, %s, %s) RETURNING id",
            (ttl_hours, p.symbol, p.entry, p.stop, p.take_profit, p.size_pct,
             p.horizon_hours, p.confidence, p.rationale, Jsonb(evidence), decision.model, decision.trace_id,
             research_id, Jsonb(signals), p.invalidation, p.risk_pct))
        return cur.fetchone()[0]


def list_theses(conn, limit: int = 20, schema: str = "thesis") -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(f"SELECT id, created_at, expires_at, symbol, entry, stop, take_profit, size_pct, risk_pct, "
                    f"horizon_hours, confidence, status, research_id FROM {_schema(schema)}.theses "
                    "ORDER BY created_at DESC, id DESC LIMIT %s", (limit,))
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

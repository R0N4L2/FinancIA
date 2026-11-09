"""Guarda cada investigación en thesis.research, con su evidencia, para que una tesis pueda citarla."""
import re

from psycopg.types.json import Jsonb

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def save_research(conn, r, schema: str = "thesis") -> int:
    if not _IDENT.fullmatch(schema):
        raise ValueError(f"esquema no válido: {schema}")
    with conn.cursor() as cur:
        cur.execute(
            f"INSERT INTO {schema}.research (question, answer, status, reasons, evidence, cited, invalid_citations, "
            "rounds, tool_calls, models, input_tokens, output_tokens, cache_read_tokens, trace_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (r.question, r.answer, r.status, Jsonb(r.reasons), Jsonb(r.evidence), r.cited, r.invalid_citations,
             r.rounds, r.tool_calls, r.models, r.input_tokens, r.output_tokens, r.cache_read_tokens,
             r.trace_id))
        return cur.fetchone()[0]


def load_research(conn, research_id: int, schema: str = "thesis"):
    """Recupera una investigación guardada (None si no existe)."""
    from .agent import ResearchResult
    if not _IDENT.fullmatch(schema):
        raise ValueError(f"esquema no válido: {schema}")
    with conn.cursor() as cur:
        cur.execute(f"SELECT question, answer, status, reasons, evidence, cited, invalid_citations, rounds, "
                    f"tool_calls, models, input_tokens, output_tokens, cache_read_tokens, trace_id, created_at "
                    f"FROM {schema}.research WHERE id = %s", (research_id,))
        row = cur.fetchone()
    if row is None:
        return None
    (question, answer, status, reasons, evidence, cited, invalid, rounds, tool_calls, models, tin, tout, tcache,
     trace_id, created_at) = row
    return ResearchResult(question, answer, status, evidence=evidence, reasons=reasons, cited=list(cited),
                          invalid_citations=list(invalid), rounds=rounds, tool_calls=tool_calls, models=list(models),
                          input_tokens=tin, output_tokens=tout, cache_read_tokens=tcache, trace_id=trace_id,
                          created_at=created_at)

"""Guarda cada investigación en thesis.research, con su evidencia, para que una tesis pueda citarla."""
import re

from psycopg.types.json import Jsonb

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def save_research(conn, r, schema: str = "thesis") -> int:
    if not _IDENT.match(schema):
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

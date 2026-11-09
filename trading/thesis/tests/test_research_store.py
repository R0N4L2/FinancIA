"""Cada investigación queda guardada con su evidencia y su calificación (trazabilidad de las tesis)."""
from pathlib import Path

import psycopg
import pytest

from thesis.retrieval.agent import ResearchResult
from thesis.retrieval.store import save_research

SCHEMA = Path(__file__).resolve().parent.parent / "db" / "thesis.sql"


@pytest.fixture
def conn():
    try:
        c = psycopg.connect("dbname=trader_ia", connect_timeout=3)
    except psycopg.Error:
        pytest.skip("PostgreSQL no disponible")
    with c.cursor() as cur:
        cur.execute(SCHEMA.read_text().replace("thesis.", "t_rs_thesis.").replace(
            "SCHEMA IF NOT EXISTS thesis", "SCHEMA IF NOT EXISTS t_rs_thesis"))
    yield c
    c.rollback()   # nada queda guardado
    c.close()


def test_saves_result_with_evidence_and_reasons(conn):
    r = ResearchResult("¿BTC?", "Cae [N1]", "insufficient", evidence=[{"ref": "N1", "kind": "news"}],
                       reasons=["falta mercado"], cited=["N1"], rounds=2, tool_calls=3, requests=5,
                       models=["claude-sonnet-5-5"], input_tokens=900, output_tokens=80, trace_id="ab" * 16)
    rid = save_research(conn, r, schema="t_rs_thesis")
    with conn.cursor() as cur:
        cur.execute("SELECT status, sufficient, evidence->0->>'ref', reasons->>0, models, trace_id "
                    "FROM t_rs_thesis.research WHERE id = %s", (rid,))
        assert cur.fetchone() == ("insufficient", False, "N1", "falta mercado", ["claude-sonnet-5-5"], "ab" * 16)


def test_unknown_status_is_rejected_by_the_database(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        save_research(conn, ResearchResult("q", "a", "comprar"), schema="t_rs_thesis")


def test_schema_name_is_validated(conn):
    with pytest.raises(ValueError):
        save_research(conn, ResearchResult("q", "a", "sufficient"), schema="x; DROP")

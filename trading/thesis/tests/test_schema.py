"""El esquema `thesis` rechaza en la base de datos lo que nunca debe existir (defensa además del código)."""
from pathlib import Path

import psycopg
import pytest

SCHEMA = Path(__file__).resolve().parent.parent / "db" / "thesis.sql"


@pytest.fixture
def cur():
    try:
        conn = psycopg.connect("dbname=trader_ia", connect_timeout=3)
    except psycopg.Error:
        pytest.skip("PostgreSQL no disponible")
    with conn.cursor() as c:
        c.execute("SET search_path TO pg_temp")   # nada de lo que hace el test queda guardado
        c.execute(SCHEMA.read_text().replace("thesis.", "test_thesis.").replace("SCHEMA IF NOT EXISTS thesis",
                                                                                  "SCHEMA IF NOT EXISTS test_thesis"))
        yield c
    conn.rollback()
    conn.close()


def _insert(cur, **over):
    row = {"symbol": "BTC/USDT", "entry": 100.0, "stop": 95.0, "take_profit": 110.0, "size_pct": 0.05,
           "horizon_hours": 24, "confidence": 0.6, "rationale": "x", "evidence": "[]", **over}
    cur.execute("INSERT INTO test_thesis.theses (symbol, entry, stop, take_profit, size_pct, horizon_hours, "
                "confidence, rationale, evidence) VALUES (%(symbol)s, %(entry)s, %(stop)s, %(take_profit)s, "
                "%(size_pct)s, %(horizon_hours)s, %(confidence)s, %(rationale)s, %(evidence)s::jsonb) "
                "RETURNING id, status, expires_at > created_at", row)
    return cur.fetchone()


def test_valid_thesis_starts_as_draft_and_expires_later(cur):
    _id, status, expires_later = _insert(cur)
    assert status == "draft" and expires_later


@pytest.mark.parametrize("over", [
    {"stop": None},                    # stop obligatorio
    {"stop": 101.0},                   # en largo, el stop va por debajo de la entrada
    {"take_profit": 99.0},             # y el objetivo por encima
    {"size_pct": 0.5},                 # tamaño fuera de límites
    {"confidence": 1.5},
    {"horizon_hours": 0},
])
def test_invalid_thesis_is_rejected_by_the_database(cur, over):
    with pytest.raises(psycopg.errors.IntegrityError):
        _insert(cur, **over)


def test_unknown_status_is_rejected(cur):
    _id, *_ = _insert(cur)
    # lo para el trigger del ciclo de vida (y, si no, el CHECK del estado)
    with pytest.raises((psycopg.errors.IntegrityError, psycopg.errors.RaiseException)):
        cur.execute("UPDATE test_thesis.theses SET status = 'ejecutar_en_real' WHERE id = %s", (_id,))

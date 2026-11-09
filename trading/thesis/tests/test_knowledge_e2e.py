"""De punta a punta: noticias -> CocoIndex (incremental) -> txtai (híbrida) en esquemas temporales.

Usa el modelo de embeddings real (debe estar en la caché local) y PostgreSQL con pgvector. Borra todo al acabar.
"""
import asyncio
import os
from pathlib import Path

import psycopg
import pytest

SCHEMAS = ("t_kn_src", "t_kn_docs", "t_kn_search")
INTEL_SQL = Path(__file__).resolve().parent.parent / "db" / "intel.sql"
HACK, FED, ETF = "hack", "fed", "etf"


def _model_cached() -> bool:
    return any((Path.home() / ".cache" / "huggingface" / "hub").glob("models--BAAI--bge-small-en-v1.5"))


pytestmark = pytest.mark.skipif(not _model_cached(), reason="modelo de embeddings no descargado")


@pytest.fixture
def env(tmp_path, monkeypatch):
    try:
        conn = psycopg.connect("dbname=trader_ia", connect_timeout=3)
    except psycopg.Error:
        pytest.skip("PostgreSQL no disponible")
    with conn.cursor() as cur:
        for s in SCHEMAS:
            cur.execute(f"DROP SCHEMA IF EXISTS {s} CASCADE")
        cur.execute(INTEL_SQL.read_text().replace("intel.", "t_kn_src.").replace(
            "SCHEMA IF NOT EXISTS intel", "SCHEMA IF NOT EXISTS t_kn_src"))
        cur.executemany("INSERT INTO t_kn_src.news (id, published_at, source, category, title, link, summary) "
                        "VALUES (%s, now(), 'test', 'crypto', %s, %s, %s)", [
                            (HACK, "Exchange hacked, $200M stolen", "https://x.test/1", "Hot wallets drained."),
                            (FED, "Fed holds rates steady", "https://x.test/2", "Cuts expected later."),
                            (ETF, "Bitcoin ETF inflows surge", "https://x.test/3", "Institutions buy.")])
    conn.commit()
    monkeypatch.setenv("KNOWLEDGE_SOURCE_SCHEMA", "t_kn_src")
    monkeypatch.setenv("KNOWLEDGE_SCHEMA", "t_kn_docs")
    monkeypatch.setenv("KNOWLEDGE_APP_NAME", "TestKnowledgeE2E")
    monkeypatch.setenv("COCOINDEX_DB", str(tmp_path / "coco.db"))
    yield conn, tmp_path
    with conn.cursor() as cur:
        for s in SCHEMAS:
            cur.execute(f"DROP SCHEMA IF EXISTS {s} CASCADE")
    conn.commit()
    conn.close()


async def _run_flow(state: Path):
    from thesis.knowledge.flow import app
    h = app(state).update()
    await h
    return h.stats()


def test_incremental_index_and_hybrid_search(env):
    # CocoIndex enlaza su entorno al bucle de eventos: todo el escenario corre en uno solo (el CLI, uno por proceso)
    asyncio.run(_scenario(*env))


async def _scenario(conn, tmp):
    from thesis.knowledge.search import KnowledgeIndex

    await _run_flow(tmp)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*), count(embedding) FROM t_kn_docs.news")
        assert cur.fetchone() == (3, 3)

    idx = KnowledgeIndex("dbname=trader_ia", schema="t_kn_search", state_dir=tmp)
    assert idx.sync(conn, source_schema="t_kn_docs") == {"indexed": 3, "deleted": 0, "total": 3}
    assert idx.search("security breach theft", k=1)[0]["id"] == HACK
    assert idx.sync(conn, source_schema="t_kn_docs")["indexed"] == 0          # nada cambió
    idx.close()

    with conn.cursor() as cur:   # cambia una noticia y borra otra
        cur.execute("UPDATE t_kn_src.news SET summary = 'Powell signals a cut in December.' WHERE id = %s", (FED,))
        cur.execute("DELETE FROM t_kn_src.news WHERE id = %s", (ETF,))
    conn.commit()
    await _run_flow(tmp)
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM t_kn_docs.news ORDER BY id")
        assert [r[0] for r in cur.fetchall()] == [FED, HACK]

    idx = KnowledgeIndex("dbname=trader_ia", schema="t_kn_search", state_dir=tmp)   # se reabre desde disco
    assert idx.sync(conn, source_schema="t_kn_docs") == {"indexed": 1, "deleted": 1, "total": 2}
    hit = idx.search("December rate cut", k=1)[0]
    assert hit["id"] == FED and "December" in hit["text"]
    assert idx.search("bitcoin etf", k=5, category="crypto") and all(r["id"] != ETF for r in idx.search("bitcoin etf", k=5))
    idx.close()

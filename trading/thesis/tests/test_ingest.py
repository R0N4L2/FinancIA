"""Ingesta: almacenamiento idempotente en PostgreSQL y orquestación tolerante a fallos."""
import json
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest

from thesis.ingest.normalize import from_macro_signals, from_news
from thesis.ingest.run import TOOLS, ingest
from thesis.ingest.store import save_news, save_observations

FIX = Path(__file__).parent / "fixtures"
SQL = Path(__file__).resolve().parent.parent / "db" / "intel.sql"


def load(name: str) -> dict:
    return json.loads((FIX / f"{name}.json").read_text())


@pytest.fixture
def conn():
    try:
        c = psycopg.connect("dbname=trader_ia", connect_timeout=3)
    except psycopg.Error:
        pytest.skip("PostgreSQL no disponible")
    with c.cursor() as cur:   # esquema de prueba dentro de la transacción: se deshace al final
        cur.execute(SQL.read_text().replace("intel.", "test_intel.").replace("SCHEMA IF NOT EXISTS intel",
                                                                              "SCHEMA IF NOT EXISTS test_intel"))
    yield c
    c.rollback()
    c.close()


def test_observations_are_idempotent(conn):
    obs = from_macro_signals(load("intel_macro_signals"))
    assert save_observations(conn, obs, schema="test_intel") == len(obs)
    assert save_observations(conn, obs, schema="test_intel") == 0          # repetir no duplica
    with conn.cursor() as cur:
        cur.execute("SELECT value FROM test_intel.observations WHERE series = 'macro.vix'")
        assert cur.fetchone()[0] == pytest.approx(25.64)


def test_news_is_idempotent_and_latest_view_works(conn):
    items = from_news(load("intel_news_feed"))
    assert save_news(conn, items, schema="test_intel") == len(items)
    assert save_news(conn, items, schema="test_intel") == 0
    save_observations(conn, from_macro_signals(load("intel_macro_signals")), schema="test_intel")
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM test_intel.latest WHERE series LIKE 'macro.%'")
        assert cur.fetchone()[0] == 4


class FakeClient:
    """Responde con las respuestas reales guardadas; una herramienta falla a propósito."""
    def __init__(self, broken: str):
        self.broken = broken

    async def call(self, name: str, args: dict, timeout: float) -> dict:
        if name == self.broken:
            raise TimeoutError("sin respuesta")
        return load(name)


@pytest.mark.asyncio
async def test_one_failing_tool_does_not_stop_the_rest(conn, monkeypatch):
    monkeypatch.setattr(conn, "commit", lambda: None)   # ingest confirma por herramienta; aquí no debe quedar nada
    from thesis.ingest.rss import FEEDS

    async def fake_fetch(feed):   # copias reales de los feeds; el BCE falla a propósito
        if feed.name == "ecb":
            raise ConnectionError("caído")
        return (FIX / f"rss_{feed.name}.xml").read_bytes()

    report = await ingest(FakeClient(broken="intel_yield_curve"), conn, schema="test_intel",
                          now=datetime(2026, 11, 8, 5, tzinfo=timezone.utc), feeds=FEEDS, fetch=fake_fetch)
    assert report["errors"] == {"intel_yield_curve": "TimeoutError", "rss:ecb": "ConnectionError"}
    with conn.cursor() as cur:
        cur.execute("SELECT category, count(*) FROM test_intel.news GROUP BY 1")
        cats = dict(cur.fetchall())
    assert cats.get("crypto", 0) > 0 and cats.get("central_bank", 0) > 0
    assert report["observations"] > 0 and report["news"] > 0
    assert report["stale"] and all(s.startswith("cb.") for s in report["stale"])   # tipos oficiales caducados


def test_selected_tools_are_the_documented_ones():
    from thesis.ingest.run import NEWS_CATEGORIES
    assert set(TOOLS) == {"intel_macro_signals", "intel_yield_curve", "intel_central_bank_rates",
                          "intel_net_liquidity", "intel_market_quotes", "intel_crypto_quotes"}
    assert NEWS_CATEGORIES == ("finance", "energy", "geopolitics", "government")

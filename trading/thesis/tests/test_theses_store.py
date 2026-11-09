"""Una tesis se guarda como borrador, con su investigación, evidencia, señales y caducidad."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest

from thesis.decision.analyst import Decision
from thesis.decision.limits import Proposal
from thesis.decision.store import list_theses, save_draft
from thesis.retrieval.agent import ResearchResult
from thesis.retrieval.store import load_research, save_research

SCHEMA = Path(__file__).resolve().parent.parent / "db" / "thesis.sql"
S = "t_th_thesis"


@pytest.fixture
def conn():
    try:
        c = psycopg.connect("dbname=trader_ia", connect_timeout=3)
    except psycopg.Error:
        pytest.skip("PostgreSQL no disponible")
    with c.cursor() as cur:
        cur.execute(SCHEMA.read_text().replace("thesis.", f"{S}.").replace(
            "SCHEMA IF NOT EXISTS thesis", f"SCHEMA IF NOT EXISTS {S}"))
    yield c
    c.rollback()
    c.close()


def decision():
    p = Proposal("BTC/USDT", 100.0, 96.0, 110.0, 0.05, 48, 0.6, "rebote [C1]", "cierre < 95", ["N1", "C1"])
    return Decision("draft", p, model="claude-sonnet-5-5", trace_id="cd" * 16)


def test_draft_is_saved_with_research_link_evidence_and_expiry(conn):
    r = ResearchResult("¿BTC?", "cae [N1][C1]", "sufficient",
                       evidence=[{"ref": "N1", "kind": "news"}, {"ref": "C1", "kind": "market"},
                                 {"ref": "N2", "kind": "news"}], cited=["N1", "C1"])
    rid = save_research(conn, r, schema=S)
    now = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)
    tid = save_draft(conn, decision(), research_id=rid, research=r, signals={"price": 100.0}, ttl_hours=2,
                     now=now, schema=S)
    with conn.cursor() as cur:
        cur.execute(f"SELECT status, expires_at - created_at, research_id, jsonb_array_length(evidence), signals->>'price', "
                    f"invalidation, analyst_model, risk_pct FROM {S}.theses WHERE id = %s", (tid,))
        status, expires, rid2, n_ev, price, inv, model, risk = cur.fetchone()
    assert status == "draft" and expires == timedelta(hours=2) and rid2 == rid
    assert n_ev == 2 and price == "100.0" and inv == "cierre < 95" and model == "claude-sonnet-5-5"
    assert abs(risk - 0.05 * 0.04) < 1e-12
    rows = list_theses(conn, schema=S)
    assert rows[0]["id"] == tid and rows[0]["symbol"] == "BTC/USDT"


def test_research_round_trips(conn):
    r = ResearchResult("q", "a [N1]", "sufficient", evidence=[{"ref": "N1"}], cited=["N1"], models=["m"])
    back = load_research(conn, save_research(conn, r, schema=S), schema=S)
    assert (back.question, back.status, back.cited, back.evidence, back.models) == ("q", "sufficient", ["N1"],
                                                                                    [{"ref": "N1"}], ["m"])
    assert back.created_at is not None
    assert load_research(conn, 999999, schema=S) is None

"""Ciclo de vida de una tesis contra PostgreSQL: guard -> revisor -> confirmación humana, con auditoría.

La base de datos también impone el ciclo: transiciones no permitidas y 'approved' sin confirmación humana fallan.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest

from thesis.control import workflow as wf
from thesis.control.reviewer import Review

SCHEMA = Path(__file__).resolve().parent.parent / "db" / "thesis.sql"
S = "t_wf_thesis"
SIG = {"symbol": "BTC/USDT", "price": 100.1, "stale": False, "1h": {"atr14": 1.0}}


@pytest.fixture
def conn():
    try:
        c = psycopg.connect("dbname=trader_ia", connect_timeout=3)
    except psycopg.Error:
        pytest.skip("PostgreSQL no disponible")
    with c.cursor() as cur:
        cur.execute(f"DROP SCHEMA IF EXISTS {S} CASCADE")
        cur.execute(SCHEMA.read_text().replace("thesis.", f"{S}.").replace(
            "SCHEMA IF NOT EXISTS thesis", f"SCHEMA IF NOT EXISTS {S}"))
    c.commit()
    yield c
    c.rollback()
    with c.cursor() as cur:
        cur.execute(f"DROP SCHEMA IF EXISTS {S} CASCADE")
    c.commit()
    c.close()


def draft(conn, symbol="BTC/USDT", size=0.05, confidence=0.6, hours=2, research_status="sufficient"):
    with conn.cursor() as cur:
        cur.execute(f"INSERT INTO {S}.research (question, answer, status, models) VALUES ('q', 'a', %s, "
                    "'{claude-sonnet-5-5}') RETURNING id", (research_status,))
        rid = cur.fetchone()[0]
        cur.execute(f"INSERT INTO {S}.theses (symbol, entry, stop, take_profit, size_pct, risk_pct, horizon_hours, "
                    "confidence, rationale, analyst_model, research_id, expires_at) VALUES (%s, 100, 96, 110, %s, "
                    "%s, 48, %s, 'r', 'claude-sonnet-5-5', %s, now() + %s) RETURNING id",
                    (symbol, size, size * 0.04, confidence, rid, timedelta(hours=hours)))
        return cur.fetchone()[0]


def approving_reviewer(thesis, signals, client, model, forbidden, tracer=None):
    assert "claude-sonnet-5-5" in forbidden and thesis["evidence"] == []
    return Review("ok", "approve", reasons=["bien"], model=model)


def status(conn, tid):
    with conn.cursor() as cur:
        cur.execute(f"SELECT status FROM {S}.theses WHERE id = %s", (tid,))
        return cur.fetchone()[0]


def events(conn, tid):
    with conn.cursor() as cur:
        cur.execute(f"SELECT from_status, to_status, actor FROM {S}.events WHERE thesis_id = %s ORDER BY id", (tid,))
        return cur.fetchall()


def control(conn, tid, reviewer=approving_reviewer):
    return wf.run_control(conn, tid, client=None, reviewer_model="claude-opus-5-5", analyst_model="claude-sonnet-5-5",
                          signals_fn=lambda c, sym: SIG, reviewer=reviewer, schema=S)


def test_full_path_to_human_approval(conn):
    tid = draft(conn)
    res = control(conn, tid)
    assert res.status == "pending_confirmation" and status(conn, tid) == "pending_confirmation"
    assert [p["id"] for p in wf.pending(conn, schema=S)] == [tid]
    ok, reasons = wf.human_decision(conn, tid, "approve", "ronald", "ok", signals_fn=lambda c, s: SIG, schema=S)
    assert ok and status(conn, tid) == "approved", reasons
    assert events(conn, tid) == [("draft", "under_review", "guard"), ("under_review", "pending_confirmation",
                                                                      "reviewer:claude-opus-5-5"),
                                 ("pending_confirmation", "approved", "humano:ronald")]
    with conn.cursor() as cur:
        cur.execute(f"SELECT verdict, model FROM {S}.reviews WHERE thesis_id = %s", (tid,))
        assert cur.fetchone() == ("approve", "claude-opus-5-5")


def test_guard_rejection_never_reaches_the_reviewer(conn):
    tid = draft(conn, confidence=0.4)
    called = []
    res = control(conn, tid, reviewer=lambda *a, **k: called.append(1))
    assert res.status == "guard_rejected" and not called and any("confianza" in r for r in res.reasons)
    assert status(conn, tid) == "guard_rejected"


def test_exposure_and_duplicates_count_other_active_theses(conn):
    first = draft(conn)
    control(conn, first)
    second = draft(conn)
    res = control(conn, second)
    assert res.status == "guard_rejected" and any("ya hay" in r for r in res.reasons)


def test_reviewer_rejection_and_errors(conn):
    tid = draft(conn)
    res = control(conn, tid, reviewer=lambda *a, **k: Review("ok", "reject", reasons=["evidencia floja"],
                                                             model="claude-opus-5-5"))
    assert res.status == "review_rejected" and status(conn, tid) == "review_rejected"
    tid2 = draft(conn, symbol="ETH/USDT")
    res = control(conn, tid2, reviewer=lambda *a, **k: Review("error", None, reasons=["API caída"]))
    assert res.status == "under_review" and status(conn, tid2) == "under_review"   # se puede reintentar
    res = control(conn, tid2)
    assert res.status == "pending_confirmation"


def test_human_reject_and_note(conn):
    tid = draft(conn)
    control(conn, tid)
    ok, _ = wf.human_decision(conn, tid, "reject", "ronald", "no me convence", signals_fn=lambda c, s: SIG, schema=S)
    assert ok and status(conn, tid) == "rejected"


def test_approval_rechecks_price_and_expiry(conn):
    tid = draft(conn)
    control(conn, tid)
    moved = {**SIG, "price": 103.0}
    ok, reasons = wf.human_decision(conn, tid, "approve", "ronald", None, signals_fn=lambda c, s: moved, schema=S)
    assert not ok and any("se ha movido" in r for r in reasons) and status(conn, tid) == "pending_confirmation"


def test_expiry_sweeps_stale_theses(conn):
    tid = draft(conn, hours=-1)
    assert wf.expire_stale(conn, schema=S) == 1 and status(conn, tid) == "expired"
    assert events(conn, tid)[-1][1:] == ("expired", "caducidad")


def test_database_forbids_approval_without_human_confirmation(conn):
    tid = draft(conn)
    control(conn, tid)
    conn.commit()
    with pytest.raises(psycopg.errors.RaiseException, match="confirmación humana"), conn.cursor() as cur:
        cur.execute(f"UPDATE {S}.theses SET status = 'approved' WHERE id = %s", (tid,))
    conn.rollback()


def test_database_forbids_skipping_steps(conn):
    tid = draft(conn)
    conn.commit()
    with pytest.raises(psycopg.errors.RaiseException, match="transición"), conn.cursor() as cur:
        cur.execute(f"UPDATE {S}.theses SET status = 'pending_confirmation' WHERE id = %s", (tid,))
    conn.rollback()
    with pytest.raises(psycopg.errors.RaiseException), conn.cursor() as cur:
        cur.execute(f"INSERT INTO {S}.theses (symbol, entry, stop, size_pct, horizon_hours, confidence, rationale, "
                    "status) VALUES ('BTC/USDT', 100, 96, 0.05, 48, 0.6, 'r', 'approved')")
    conn.rollback()


def test_thesis_content_is_frozen_after_creation(conn):
    tid = draft(conn)
    control(conn, tid)
    conn.commit()
    for change in ("size_pct = 0.10", "expires_at = now() + interval '30 days'", "stop = 90"):
        with pytest.raises(psycopg.errors.RaiseException, match="no se puede modificar"), conn.cursor() as cur:
            cur.execute(f"UPDATE {S}.theses SET {change} WHERE id = %s", (tid,))
        conn.rollback()


def test_events_are_written_by_the_database_with_the_real_role(conn):
    tid = draft(conn)
    conn.commit()
    with conn.cursor() as cur:   # incluso un UPDATE directo (sin pasar por la aplicación) deja rastro
        cur.execute(f"UPDATE {S}.theses SET status = 'expired' WHERE id = %s", (tid,))
        cur.execute(f"SELECT from_status, to_status, actor, db_role = current_user FROM {S}.events "
                    "WHERE thesis_id = %s", (tid,))
        assert cur.fetchall() == [("draft", "expired", "desconocido", True)]


def test_one_active_thesis_per_symbol_is_also_a_database_rule(conn):
    a, b = draft(conn), draft(conn)
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(f"UPDATE {S}.theses SET status = 'under_review' WHERE id = %s", (a,))
        with pytest.raises(psycopg.errors.UniqueViolation):
            cur.execute(f"UPDATE {S}.theses SET status = 'under_review' WHERE id = %s", (b,))
    conn.rollback()


def test_a_second_concurrent_review_is_refused(conn):
    tid = draft(conn)
    inner = {}

    def slow_reviewer(*a, **k):   # mientras revisa, otro proceso intenta revisar la misma tesis
        inner["res"] = control(conn, tid)
        return Review("ok", "approve", reasons=["bien"], model="claude-opus-5-5")
    res = control(conn, tid, reviewer=slow_reviewer)
    assert inner["res"].status == "under_review" and any("en curso" in r for r in inner["res"].reasons)
    assert res.status == "pending_confirmation"


def test_review_is_kept_even_if_the_thesis_expired_meanwhile(conn):
    tid = draft(conn)

    def reviewer_while_expiring(*a, **k):
        with conn.cursor() as cur:
            cur.execute(f"UPDATE {S}.theses SET status = 'expired' WHERE id = %s", (tid,))
        conn.commit()
        return Review("ok", "approve", reasons=["bien"], model="claude-opus-5-5")
    res = control(conn, tid, reviewer=reviewer_while_expiring)
    assert res.status == "expired" and any("cambió de estado" in r for r in res.reasons)
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {S}.reviews WHERE thesis_id = %s", (tid,))
        assert cur.fetchone()[0] == 1


def test_expire_twice_does_not_fail(conn):
    draft(conn, hours=-1)
    assert wf.expire_stale(conn, schema=S) == 1 and wf.expire_stale(conn, schema=S) == 0


def test_approval_refuses_if_the_thesis_differs_from_what_was_shown(conn):
    tid = draft(conn)
    control(conn, tid)
    shown = {**wf.pending(conn, schema=S)[0], "size_pct": 0.01}
    ok, reasons = wf.human_decision(conn, tid, "approve", "ronald", None, signals_fn=lambda c, s: SIG,
                                    expected=shown, schema=S)
    assert not ok and any("no coincide" in r for r in reasons)


def test_reject_needs_no_confirmation_row(conn):
    tid = draft(conn)
    control(conn, tid)
    ok, _ = wf.human_decision(conn, tid, "reject", "ronald", "no", signals_fn=lambda c, s: SIG, schema=S)
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {S}.confirmations WHERE thesis_id = %s", (tid,))
        assert ok and cur.fetchone()[0] == 0


def test_insert_cannot_choose_its_own_dates(conn):
    with pytest.raises(psycopg.errors.RaiseException, match="48 h"), conn.cursor() as cur:
        cur.execute(f"INSERT INTO {S}.theses (symbol, entry, stop, size_pct, horizon_hours, confidence, rationale, "
                    "expires_at) VALUES ('BTC/USDT', 100, 96, 0.05, 48, 0.6, 'r', 'infinity')")
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute(f"INSERT INTO {S}.theses (symbol, entry, stop, size_pct, horizon_hours, confidence, rationale, "
                    "created_at) VALUES ('BTC/USDT', 100, 96, 0.05, 48, 0.6, 'r', '2020-01-01') RETURNING created_at")
        assert cur.fetchone()[0].year >= 2026


def test_lifecycle_functions_pin_their_search_path_and_are_not_public(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT p.proname, p.proconfig, has_function_privilege('public', p.oid, 'EXECUTE') "
                    "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = %s", (S,))
        rows = cur.fetchall()
    assert {r[0] for r in rows} == {"check_transition", "audit_transition", "check_position"}
    assert all(r[1] and any(c.startswith("search_path=pg_catalog") for c in r[1]) and not r[2] for r in rows)


def test_audit_function_cannot_be_reused_on_another_table(conn):
    with conn.cursor() as cur:
        cur.execute(f"CREATE TABLE {S}.fake (id bigint, status text)")
        cur.execute(f"CREATE TRIGGER t AFTER UPDATE OF status ON {S}.fake FOR EACH ROW "
                    f"EXECUTE FUNCTION {S}.audit_transition()")
        cur.execute(f"INSERT INTO {S}.fake VALUES (1, 'a')")
        with pytest.raises(psycopg.errors.RaiseException, match="solo audita"):
            cur.execute(f"UPDATE {S}.fake SET status = 'b'")
    conn.rollback()


def test_only_approved_theses_open_paper_positions(conn):
    tid = draft(conn)
    with pytest.raises(psycopg.errors.RaiseException, match="aprobada"), conn.cursor() as cur:
        cur.execute(f"INSERT INTO {S}.paper_positions (thesis_id, symbol, qty, entry_price, stop) "
                    "VALUES (%s, 'BTC/USDT', 1, 100, 96)", (tid,))
    conn.rollback()

"""Ciclo de vida de una tesis: borrador -> guard -> revisor independiente -> confirmación humana.

Cada cambio de estado se hace de forma condicional (solo desde el estado esperado); el trigger de la base de datos
lo vuelve a comprobar y lo audita en thesis.events. El guard se serializa con un cerrojo y cada revisión se reserva
antes de llamar a la API. Nada de aquí ejecuta órdenes.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from psycopg.types.json import Jsonb

from .guard import Policy, check
from .reviewer import Review, review as default_reviewer

_IDENT = re.compile(r"[a-z_][a-z0-9_]*")
ACTIVE = ("under_review", "pending_confirmation", "approved")
EXPIRABLE = ("draft", "under_review", "pending_confirmation", "approved")
REVIEW_LEASE = "15 minutes"     # una revisión reservada y no terminada se puede reintentar pasado este tiempo
SHOWN_FIELDS = ("symbol", "entry", "stop", "take_profit", "size_pct", "confidence", "expires_at")


class StateError(Exception):
    """La tesis ya no está en el estado esperado (otro proceso la cambió)."""


@dataclass
class ControlResult:
    status: str
    reasons: list[str] = field(default_factory=list)
    review: Review | None = None


def _s(schema: str) -> str:
    if not _IDENT.fullmatch(schema):
        raise ValueError(f"esquema no válido: {schema}")
    return schema


def load(conn, tid: int, schema: str = "thesis") -> dict | None:
    with conn.cursor() as cur:
        cur.execute(f"SELECT t.*, r.status AS research_status, r.models AS research_models "
                    f"FROM {_s(schema)}.theses t LEFT JOIN {schema}.research r ON r.id = t.research_id "
                    "WHERE t.id = %s", (tid,))
        row = cur.fetchone()
        return dict(zip([c.name for c in cur.description], row)) if row else None


def _actor(cur, actor: str, detail: dict | None = None) -> None:
    """Quién y por qué, para el trigger de auditoría (solo durante esta transacción)."""
    cur.execute("SELECT set_config('app.thesis_actor', %s, true), set_config('app.thesis_detail', %s, true)",
                (actor, json.dumps(detail or {}, ensure_ascii=False, default=str)))


def transition(conn, tid: int, frm: str, to: str, actor: str, detail: dict | None = None,
               schema: str = "thesis") -> None:
    with conn.cursor() as cur:
        _actor(cur, actor, detail)
        cur.execute(f"UPDATE {_s(schema)}.theses SET status = %s WHERE id = %s AND status = %s RETURNING id",
                    (to, tid, frm))
        if cur.fetchone() is None:
            raise StateError(f"la tesis #{tid} ya no está en {frm}")


def expire_stale(conn, schema: str = "thesis") -> int:
    """Caduca lo que nadie confirmó a tiempo, en una sola sentencia (seguro con varios procesos a la vez)."""
    with conn.cursor() as cur:
        _actor(cur, "caducidad")
        cur.execute(f"WITH s AS (SELECT id FROM {_s(schema)}.theses WHERE status = ANY(%s) AND expires_at <= now() "
                    f"FOR UPDATE SKIP LOCKED) UPDATE {schema}.theses t SET status = 'expired' FROM s "
                    "WHERE t.id = s.id RETURNING t.id", (list(EXPIRABLE),))
        n = len(cur.fetchall())
    conn.commit()
    return n


def _context(conn, t: dict, signals: dict, schema: str) -> dict:
    with conn.cursor() as cur:
        # activas: en revisión, pendientes, aprobadas o ejecutadas con la posición paper aún abierta
        cur.execute(f"SELECT symbol, size_pct FROM {schema}.theses t WHERE id <> %s AND (status = ANY(%s) OR "
                    f"(status = 'executed' AND EXISTS (SELECT 1 FROM {schema}.paper_positions p "
                    "WHERE p.thesis_id = t.id AND p.closed_at IS NULL)))", (t["id"], list(ACTIVE)))
        active = cur.fetchall()
        cur.execute(f"SELECT count(*) FROM {schema}.events WHERE from_status = 'draft' AND to_status = 'under_review' "
                    "AND at > now() - interval '24 hours'")
        recent = cur.fetchone()[0]
    return {"now": datetime.now(timezone.utc), "research_status": t["research_status"] or "sin investigación",
            "exposure": sum(s for _, s in active), "active_symbols": {sym for sym, _ in active},
            "recent_count": recent, "signals": signals}


def _signals(signals_fn, conn, symbol: str) -> dict:
    try:
        return signals_fn(conn, symbol)
    except LookupError:
        return {"symbol": symbol, "price": 0.0, "stale": True}


def _save_review(conn, tid: int, rv: Review, model: str, schema: str) -> str:
    verdict = rv.verdict if rv.status == "ok" else "reject"   # un conflicto de modelos cuenta como rechazo
    with conn.cursor() as cur:
        cur.execute(f"INSERT INTO {schema}.reviews (thesis_id, model, verdict, reasons, trace_id, details) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (tid, rv.model or model, verdict, "\n".join(rv.reasons) or "-", rv.trace_id,
                     Jsonb({"status": rv.status, "checks": rv.checks, "concerns": rv.concerns,
                            "input_tokens": rv.input_tokens, "output_tokens": rv.output_tokens})))
    return verdict


def _guard_step(conn, tid: int, signals: dict, policy: Policy, schema: str) -> ControlResult | None:
    """Guard serializado: dos procesos no pueden pasar a la vez el control de duplicados y exposición."""
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext('thesis.guard'))")
    t = load(conn, tid, schema)
    if t["status"] not in ("draft", "under_review"):
        conn.commit()
        return ControlResult(t["status"], [f"la tesis está en {t['status']}: no hay nada que revisar"])
    # en un reintento (under_review) se vuelve a comprobar todo: el precio o la investigación pueden haber cambiado
    reasons = check({**t, "status": "draft"}, _context(conn, t, signals, schema), policy)
    if reasons and t["status"] == "draft":
        transition(conn, tid, "draft", "guard_rejected", "guard", {"reasons": reasons}, schema)
        conn.commit()
        return ControlResult("guard_rejected", reasons)
    if reasons:
        conn.commit()
        return ControlResult("under_review", reasons)
    if t["status"] == "draft":
        transition(conn, tid, "draft", "under_review", "guard", {}, schema)
    conn.commit()
    return None


def _claim_review(conn, tid: int, schema: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(f"UPDATE {schema}.theses SET review_started_at = now() WHERE id = %s AND status = 'under_review' "
                    f"AND (review_started_at IS NULL OR review_started_at < now() - interval '{REVIEW_LEASE}') "
                    "RETURNING id", (tid,))
        ok = cur.fetchone() is not None
    conn.commit()
    return ok


def run_control(conn, tid: int, client, reviewer_model: str, analyst_model: str, signals_fn,
                reviewer=default_reviewer, tracer=None, policy: Policy = Policy(),
                schema: str = "thesis") -> ControlResult:
    expire_stale(conn, schema)
    t = load(conn, tid, schema)
    conn.commit()
    if t is None:
        return ControlResult("missing", [f"no existe la tesis #{tid}"])
    signals = _signals(signals_fn, conn, t["symbol"])   # fuera del cerrojo: puede consultar el precio en vivo
    conn.commit()
    try:
        early = _guard_step(conn, tid, signals, policy, schema)
    except StateError as e:
        conn.rollback()
        return ControlResult("changed", [str(e)])
    if early:
        return early
    if not _claim_review(conn, tid, schema):
        return ControlResult("under_review", ["ya hay una revisión en curso de esta tesis"])
    t = load(conn, tid, schema)
    conn.commit()   # ninguna transacción abierta durante la llamada al revisor
    forbidden = {m for m in (t["analyst_model"], analyst_model, *(t["research_models"] or [])) if m}
    rv = reviewer(t, signals, client, reviewer_model, forbidden, tracer=tracer)
    if rv.status == "error":   # se libera la reserva: se puede reintentar con thesis review
        with conn.cursor() as cur:
            cur.execute(f"UPDATE {schema}.theses SET review_started_at = NULL WHERE id = %s", (tid,))
        conn.commit()
        return ControlResult("under_review", rv.reasons, rv)
    verdict = _save_review(conn, tid, rv, reviewer_model, schema)
    conn.commit()   # el dictamen (ya pagado) se guarda pase lo que pase después
    to = "pending_confirmation" if verdict == "approve" else "review_rejected"
    try:
        transition(conn, tid, "under_review", to, f"reviewer:{rv.model or reviewer_model}",
                   {"verdict": verdict, "reasons": rv.reasons}, schema)
        conn.commit()
    except StateError:
        conn.rollback()
        now_status = load(conn, tid, schema)["status"]
        conn.commit()
        return ControlResult(now_status, [f"la tesis cambió de estado durante la revisión ({now_status}); "
                                          "el dictamen quedó guardado"], rv)
    return ControlResult(to, rv.reasons, rv)


def pending(conn, schema: str = "thesis") -> list[dict]:
    expire_stale(conn, schema)
    with conn.cursor() as cur:
        cur.execute(f"SELECT t.id, t.created_at, t.expires_at, t.symbol, t.entry, t.stop, t.take_profit, t.size_pct, "
                    f"t.risk_pct, t.horizon_hours, t.confidence, t.rationale, t.invalidation, rv.verdict, "
                    f"rv.model AS reviewer_model, rv.reasons AS review_reasons, rv.details AS review_details "
                    f"FROM {_s(schema)}.theses t LEFT JOIN LATERAL (SELECT * FROM {schema}.reviews r "
                    "WHERE r.thesis_id = t.id ORDER BY r.id DESC LIMIT 1) rv ON true "
                    "WHERE t.status = 'pending_confirmation' ORDER BY t.expires_at")
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def human_decision(conn, tid: int, decision: str, user: str, note: str | None, signals_fn,
                   expected: dict | None = None, policy: Policy = Policy(),
                   schema: str = "thesis") -> tuple[bool, list[str]]:
    """La única vía a 'approved'. Aprobar exige una conexión con permiso para escribir confirmaciones (el rol
    thesis_human, con contraseña que solo conoce la persona; ver db/roles.sql), que la tesis sea la que se mostró y
    que el precio siga cerca de la entrada. Rechazar no necesita permisos especiales: es la opción prudente."""
    if decision not in ("approve", "reject"):
        raise ValueError(decision)
    expire_stale(conn, schema)
    t = load(conn, tid, schema)
    if t is None:
        return False, [f"no existe la tesis #{tid}"]
    if t["status"] != "pending_confirmation":
        return False, [f"la tesis #{tid} está en {t['status']}, no pendiente de confirmación"]
    if expected is not None and any(expected.get(f) != t[f] for f in SHOWN_FIELDS):
        return False, ["la tesis no coincide con la que se te mostró: vuelve a revisarla con thesis pending"]
    if decision == "approve":
        sig = _signals(signals_fn, conn, t["symbol"])
        if sig.get("stale"):
            return False, ["los precios están caducados: no se puede comprobar la entrada"]
        if abs(sig["price"] / t["entry"] - 1) > policy.max_entry_drift:
            return False, [f"el precio se ha movido a {sig['price']:g}, más de un {policy.max_entry_drift:.0%} "
                           f"de la entrada ({t['entry']:g}): vuelve a proponer"]
        with conn.cursor() as cur:
            cur.execute(f"INSERT INTO {schema}.confirmations (thesis_id, decided_by, decision, note) "
                        "VALUES (%s, %s, 'approve', %s)", (tid, user, note))
    try:
        transition(conn, tid, "pending_confirmation", "approved" if decision == "approve" else "rejected",
                   f"humano:{user}", {"note": note} if note else {}, schema)
    except StateError as e:
        conn.rollback()
        return False, [str(e)]
    conn.commit()
    return True, []

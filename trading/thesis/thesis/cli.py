"""CLI del agente de tesis.

  thesis status    configuración, base de datos y trazas
  thesis ingest    contexto macro y noticias de World Intel MCP -> esquema intel
  thesis index     noticias -> embeddings (CocoIndex, incremental) -> índice híbrido (txtai)
  thesis search Q  búsqueda híbrida en la base de conocimiento (--k, --since AAAA-MM-DD, --category)
  thesis research Q  RAG agéntico: Claude investiga con las herramientas y el código califica la evidencia
                     (llama a la API de Anthropic: cuesta dinero; --no-save para no guardar en thesis.research)
  thesis propose PAR  investigación + señales técnicas -> tesis en borrador (draft). NO ejecuta nada
                      (--research ID reutiliza una investigación guardada; --question para otra pregunta)
  thesis list         últimas tesis y su estado
  thesis review ID    guard + revisor independiente (claude-opus-5-5) sobre un borrador (propose lo hace solo)
  thesis pending      tesis que esperan tu confirmación
  thesis approve ID   apruebas tú, en una terminal interactiva, escribiendo el par (paper; se ejecuta en la fase 6)
  thesis reject ID    rechazas tú (--note para dejar el motivo)

Las fases siguientes añaden `pending`, `approve <id>` y `reject <id>` (confirmación humana).
"""
import argparse
import asyncio
import getpass
import os
import re
import sys
import urllib.request

from .config import load_settings


def _db_ok(dsn: str) -> tuple[bool, str]:
    import psycopg
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn, conn.cursor() as cur:
            cur.execute("SELECT to_regclass('thesis.theses')")
            present = cur.fetchone()[0] is not None
            cur.execute("SELECT pg_get_userbyid(nspowner) = current_user, "
                        "EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'thesis_human') "
                        "FROM pg_namespace WHERE nspname = 'thesis'")
            row = cur.fetchone()
        if not present:
            return True, "falta el esquema: psql -d trader_ia -f db/thesis.sql"
        owner, human = row
        if owner or not human:
            return True, ("esquema thesis presente, pero la confirmación humana NO está protegida: "
                          "aplica db/roles.sql (README, «Confirmación humana»)")
        return True, "esquema thesis presente; confirmación humana protegida por el rol thesis_human"
    except psycopg.Error as e:
        return False, type(e).__name__


def _phoenix(endpoint: str | None) -> str:
    if not endpoint:
        return "desactivado (PHOENIX_ENDPOINT vacío)"
    try:
        urllib.request.urlopen(endpoint.rstrip("/") + "/healthz", timeout=3)
        return f"en marcha en {endpoint}"
    except OSError:
        return f"configurado en {endpoint}, pero no responde"


def status() -> int:
    s = load_settings()
    ok, db_msg = _db_ok(s.db_dsn)
    print("Modo: paper (no hay ningún camino a dinero real)")
    print(f"Analista: {s.analyst_model} · Revisor independiente: {s.reviewer_model}")
    print(f"Límites: posición ≤ {s.max_position_pct:.0%}, riesgo por tesis ≤ {s.max_risk_pct:.1%}, "
          f"caducidad {s.ttl_hours:g} h")
    print(f"PostgreSQL: {'OK' if ok else 'ERROR'} — {db_msg}")
    print(f"Phoenix: {_phoenix(s.phoenix_endpoint)}")
    return 0 if ok else 1


def ingest() -> int:
    import psycopg

    from .ingest.run import ingest as run_ingest
    from .ingest.world_intel import WorldIntelClient
    from .telemetry import init_tracing

    s = load_settings()
    tracer = init_tracing(s.phoenix_endpoint)

    async def go() -> dict:
        with tracer.start_as_current_span("ingest.world_intel"):
            async with WorldIntelClient() as client:
                with psycopg.connect(s.db_dsn, connect_timeout=5) as conn:
                    return await run_ingest(client, conn)

    report = asyncio.run(go())
    print(f"Observaciones nuevas: {report['observations']} · Noticias nuevas: {report['news']}")
    if report["stale"]:
        print(f"Caducadas (guardadas con su fecha real): {', '.join(sorted(set(report['stale'])))}")
    if report["errors"]:
        print(f"Herramientas con fallo: {report['errors']}")
    return 2 if report["errors"] else 0


def index() -> int:
    import psycopg

    from .knowledge.flow import app
    from .knowledge.search import KnowledgeIndex
    from .telemetry import init_tracing

    s = load_settings()
    tracer = init_tracing(s.phoenix_endpoint)

    async def update():
        h = app().update()
        await h
        return h.stats()

    with tracer.start_as_current_span("knowledge.index"):
        stats = asyncio.run(update())
        proc = stats.by_component.get("_process") if hasattr(stats, "by_component") else None
        if proc:
            print(f"CocoIndex: {proc.num_adds} nuevas, {proc.num_reprocesses} recalculadas, "
                  f"{proc.num_deletes} borradas, {proc.num_unchanged} sin cambios")
        idx = KnowledgeIndex(s.db_dsn)
        with psycopg.connect(s.db_dsn, connect_timeout=5) as conn:
            r = idx.sync(conn)
        idx.close()
    print(f"txtai: {r['indexed']} indexadas, {r['deleted']} borradas, {r['total']} en total")
    return 0


def search(query: str, k: int, since: str | None, category: str | None) -> int:
    from .knowledge.search import KnowledgeIndex

    s = load_settings()
    idx = KnowledgeIndex(s.db_dsn)
    hits = idx.search(query, k=k, category=category, since=since)
    idx.close()
    if not hits:
        print("Sin resultados (¿has ejecutado thesis ingest y thesis index?)")
    for h in hits:   # texto de noticias: dato no fiable, se muestra tal cual, nunca se ejecuta
        print(f"[{h['score']:.3f}] {str(h['published_at'])[:16]} · {h['source']} · {h['title']}\n        {h['link']}")
    return 0


STATUS_LABEL = {"sufficient": "evidencia suficiente", "insufficient": "evidencia INSUFICIENTE",
                "refusal": "el modelo rechazó la petición", "truncated": "respuesta cortada",
                "limit": "se alcanzó el límite de peticiones", "error": "error de la API (resultado parcial)"}
_CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]")


def _printable(text) -> str:
    """Texto de terceros o del modelo: sin secuencias de escape que falseen lo que muestra la terminal."""
    return _CONTROL.sub("", str(text or ""))


def _run_research(question: str, s, save: bool):
    """Devuelve (resultado, id guardado, error al guardar). La investigación nunca se pierde por no poder guardarla."""
    import anthropic
    import psycopg

    from .knowledge.search import KnowledgeIndex
    from .retrieval.agent import research as run
    from .retrieval.store import save_research
    from .retrieval.tools import Toolbox
    from .telemetry import init_tracing

    tracer = init_tracing(s.phoenix_endpoint)
    idx = KnowledgeIndex(s.db_dsn)
    try:
        # autocommit: ninguna transacción queda abierta durante los minutos que dura la investigación
        with psycopg.connect(s.db_dsn, connect_timeout=5, autocommit=True) as conn:
            r = run(question, anthropic.Anthropic(), s.analyst_model, Toolbox(conn, idx), tracer=tracer,
                    max_rounds=s.research_max_rounds, max_tool_calls=s.research_max_tool_calls)
            if not save:
                return r, None, None
            try:
                return r, save_research(conn, r), None
            except psycopg.Error as e:
                return r, None, type(e).__name__
    finally:
        idx.close()


def research(question: str, save: bool) -> int:
    import psycopg

    s = load_settings()
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("Falta ANTHROPIC_API_KEY: escríbela tú en el .env de trading/thesis (nunca en el código).")
        return 1
    try:
        r, rid, save_error = _run_research(question, s, save)
    except psycopg.Error as e:
        print(f"PostgreSQL no responde o falta un esquema ({type(e).__name__}): prueba thesis status.")
        return 1
    print(_printable(r.answer) or "(sin respuesta)")   # texto basado en datos no fiables: solo se muestra
    print(f"\n— {STATUS_LABEL.get(r.status, r.status)} · {r.rounds} rondas · {r.tool_calls} herramientas · "
          f"{r.input_tokens} tokens de entrada ({r.cache_read_tokens} de caché), {r.output_tokens} de salida · "
          f"{', '.join(r.models) or 'sin respuesta del modelo'}")
    for reason in r.reasons:
        print(f"  ✗ {reason}")
    cited = set(r.cited)
    for e in r.evidence:
        if e["ref"] in cited:
            when = (e.get("observed_at") or "")[:16]
            print(_printable(f"  [{e['ref']}] {when} · {e['source']} · {e['summary'][:110]}"
                             f"{' (CADUCADO)' if e.get('stale') else ''}{'  ' + e['link'] if e.get('link') else ''}"))
    if rid:
        print(f"Guardada como thesis.research #{rid}")
    if save_error:
        print(f"No se pudo guardar en thesis.research ({save_error}); ¿falta aplicar db/thesis.sql?")
    return 0 if r.status == "sufficient" else 3


DEFAULT_QUESTION = ("¿Hay una oportunidad de compra spot en {symbol} para las próximas 24-72 horas? Revisa las "
                    "noticias recientes que le afecten (cripto, reguladores, bancos centrales), el contexto macro y "
                    "el estado técnico del par.")
_SYMBOL = re.compile(r"[A-Z0-9]{2,10}/[A-Z]{3,5}")


def _reuse_problem(r, symbol: str, max_age_hours: float, now=None) -> str | None:
    """Una investigación reutilizada debe ser reciente y tratar del mismo par (su evidencia caduca)."""
    from datetime import datetime, timedelta, timezone
    now = now or datetime.now(timezone.utc)
    if r.created_at is None or now - r.created_at > timedelta(hours=max_age_hours):
        return f"la investigación es demasiado antigua (más de {max_age_hours:g} h): lanza una nueva"
    base = symbol.split("/")[0]
    if base not in r.question.upper():
        return f"la investigación no trata de {base}: su evidencia no sirve para {symbol}"
    return None


def _run_propose(symbol: str, question: str | None, research_id: int | None, s, save: bool):
    """Devuelve (investigación, decisión, id de la tesis o None, id de la investigación o None)."""
    import anthropic
    import psycopg

    from .decision.analyst import Decision, Limits, decide
    from .decision.signals import fresh_signals
    from .decision.store import save_draft
    from .retrieval.agent import ResearchResult
    from .retrieval.store import load_research
    from .telemetry import init_tracing

    tracer = init_tracing(s.phoenix_endpoint)
    with psycopg.connect(s.db_dsn, connect_timeout=5, autocommit=True) as conn:
        try:
            signals = fresh_signals(conn, symbol)
        except LookupError as e:
            return ResearchResult(question or "", "", "insufficient"), Decision("skipped", reasons=[str(e)]), None, None
        if research_id is not None:
            r = load_research(conn, research_id)
            problem = (f"no existe thesis.research #{research_id}" if r is None
                       else _reuse_problem(r, symbol, s.ttl_hours))
            if problem:
                return ResearchResult("", "", "insufficient"), Decision("skipped", reasons=[problem]), None, None
        else:
            r, research_id, save_error = _run_research(question or DEFAULT_QUESTION.format(symbol=symbol), s, save)
            if save_error:   # sin investigación guardada la tesis perdería su trazabilidad: no se guarda
                save = False
                print(f"No se pudo guardar la investigación ({save_error}): la tesis no se guardará.")
        d = decide(r, signals, anthropic.Anthropic(), s.analyst_model,
                   Limits(s.max_position_pct, s.max_risk_pct, s.ttl_hours), tracer=tracer)
        tid = save_draft(conn, d, research_id, r, signals, s.ttl_hours) if save and d.status == "draft" else None
    return r, d, tid, research_id


def propose(symbol: str, question: str | None, research_id: int | None, save: bool, review: bool = True) -> int:
    import psycopg

    if not _SYMBOL.fullmatch(symbol):
        print("El par debe tener el formato BASE/COTIZADA, p. ej. BTC/USDT")
        return 1
    s = load_settings()
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("Falta ANTHROPIC_API_KEY: escríbela tú en el .env de trading/thesis (nunca en el código).")
        return 1
    try:
        r, d, tid, rid = _run_propose(symbol, question, research_id, s, save)
    except psycopg.errors.IntegrityError as e:   # un CHECK de la base de datos rechazó la tesis: defensa final
        print(f"La base de datos rechazó la tesis ({type(e).__name__}): no cumple los límites de db/thesis.sql.")
        return 1
    except psycopg.Error as e:
        print(f"PostgreSQL no responde o falta un esquema ({type(e).__name__}): prueba thesis status.")
        return 1
    if rid:
        print(f"Investigación: thesis.research #{rid} ({STATUS_LABEL.get(r.status, r.status)})")
    print(f"Analista: {d.status}{' · ' + d.model if d.model else ''} · {d.input_tokens} tokens de entrada, "
          f"{d.output_tokens} de salida")
    for reason in d.reasons:
        print(f"  ✗ {_printable(reason)}")
    p = d.proposal
    if d.status == "draft" and p:
        print(f"\nTesis{' #' + str(tid) if tid else ' (sin guardar)'} · {p.symbol} · compra spot · borrador")
        print(f"  entrada {p.entry:g} · stop {p.stop:g} (−{p.stop_distance:.2%}) · objetivo {p.take_profit:g} "
              f"(+{p.take_profit / p.entry - 1:.2%})")
        print(f"  tamaño {p.size_pct:.2%} del capital paper · riesgo {p.risk_pct:.2%} · horizonte {p.horizon_hours} h · "
              f"confianza {p.confidence:.0%}")
        print(f"  por qué: {_printable(p.rationale)}")
        print(f"  se invalida si: {_printable(p.invalidation)}")
        print(f"  evidencia: {', '.join(p.evidence_refs)}")
        for note in d.notes:
            print(f"  ⚠ {note}")
        print(f"No se ha ejecutado nada: la tesis caduca en {s.ttl_hours:g} h si no la confirmas.")
        if tid and review:
            print()
            from .control.workflow import StateError
            try:
                return _print_control(tid, _run_control(s, tid))
            except (StateError, psycopg.Error) as e:   # la tesis ya está guardada: el control se puede repetir
                print(f"El control no terminó ({type(e).__name__}); repítelo con: thesis review {tid}")
                return 1
        if tid:
            print(f"Revísala con: thesis review {tid}")
        return 0
    return 3 if d.status in ("no_trade", "skipped", "rejected") else 1


def _run_control(s, tid: int):
    import anthropic
    import psycopg

    from .control.workflow import run_control
    from .decision.signals import fresh_signals
    from .telemetry import init_tracing

    with psycopg.connect(s.db_dsn, connect_timeout=5) as conn:
        return run_control(conn, tid, anthropic.Anthropic(), s.reviewer_model, s.analyst_model,
                           signals_fn=fresh_signals, tracer=init_tracing(s.phoenix_endpoint))


CONTROL_LABEL = {"guard_rejected": "rechazada por el guard", "review_rejected": "rechazada por el revisor",
                 "pending_confirmation": "aprobada por el revisor: espera TU confirmación",
                 "under_review": "en revisión (la revisión falló; reinténtala con thesis review)",
                 "missing": "no existe"}


def _print_control(tid: int, res) -> int:
    print(f"Control de la tesis #{tid}: {CONTROL_LABEL.get(res.status, res.status)}")
    rv = res.review
    if rv and rv.model:
        print(f"  revisor {rv.model} · veredicto {rv.verdict or '-'} · {rv.input_tokens} tokens de entrada, "
              f"{rv.output_tokens} de salida")
    for reason in res.reasons:
        print(f"  {'✓' if res.status == 'pending_confirmation' else '✗'} {_printable(reason)}")
    for concern in (rv.concerns if rv else []):
        print(f"  ⚠ {_printable(concern)}")
    if res.status == "pending_confirmation":
        print(f"Para decidir: thesis approve {tid}  ·  thesis reject {tid} --note \"motivo\"")
        return 0
    return 3 if res.status in ("guard_rejected", "review_rejected") else 1


def review_cmd(tid: int) -> int:
    import psycopg

    from .control.workflow import StateError
    s = load_settings()
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("Falta ANTHROPIC_API_KEY: escríbela tú en el .env de trading/thesis (nunca en el código).")
        return 1
    try:
        return _print_control(tid, _run_control(s, tid))
    except StateError as e:
        print(f"{e}: otro proceso la cambió. Mira thesis list.")
        return 1
    except psycopg.Error as e:
        print(f"PostgreSQL no responde o falta aplicar db/thesis.sql ({type(e).__name__}).")
        return 1


def _pending_rows(s) -> list[dict]:
    import psycopg

    from .control.workflow import pending
    with psycopg.connect(s.db_dsn, connect_timeout=5) as conn:
        return pending(conn)


def _pending_one(s, tid: int) -> dict | None:
    return next((p for p in _pending_rows(s) if p["id"] == tid), None)


def _describe(p: dict) -> str:
    return (f"#{p['id']} {p['symbol']} · compra spot (paper) · entrada {p['entry']:g} · stop {p['stop']:g} · "
            f"objetivo {p['take_profit']:g} · tamaño {p['size_pct']:.2%} · riesgo {(p['risk_pct'] or 0):.2%} · "
            f"confianza {p['confidence']:.0%} · caduca {str(p['expires_at'])[:16]}")


def pending_cmd() -> int:
    import psycopg
    try:
        rows = _pending_rows(load_settings())
    except psycopg.Error as e:
        print(f"PostgreSQL no responde o falta aplicar db/thesis.sql ({type(e).__name__}).")
        return 1
    if not rows:
        print("No hay tesis pendientes de confirmación.")
    for p in rows:
        print(_describe(p))
        print(f"  por qué: {_printable(p['rationale'])}")
        print(f"  se invalida si: {_printable(p['invalidation'])}")
        print(f"  revisor {p['reviewer_model']}: {_printable(p['review_reasons'])}")
        for concern in (p.get("review_details") or {}).get("concerns", []):
            print(f"  ⚠ {_printable(concern)}")
    return 0


HUMAN_ROLE = "thesis_human"


def _human(s, tid: int, decision: str, note: str | None, expected: dict | None = None):
    """Aprobar conecta como thesis_human con una contraseña que tecleas tú y no se guarda en ningún sitio: es lo que
    impide que un script o un agente (que corren como tu usuario) aprueben por ti. Rechazar usa la conexión normal.

    La sesión de aprobación solo toca objetos de thesis_owner: el precio se calcula antes, en la conexión normal
    (market.ohlcv es de tu usuario y podría ejecutar código suyo), y el search_path va fijo."""
    import psycopg
    from psycopg.conninfo import conninfo_to_dict

    from .control.workflow import human_decision
    from .decision.signals import fresh_signals
    with psycopg.connect(s.db_dsn, connect_timeout=5) as app_conn:
        if decision != "approve":
            return human_decision(app_conn, tid, decision, getpass.getuser(), note, signals_fn=fresh_signals,
                                  expected=expected)
        symbol = (expected or {}).get("symbol")
        signals = fresh_signals(app_conn, symbol) if symbol else {"stale": True}
    dsn = conninfo_to_dict(s.db_dsn)
    password = getpass.getpass(f"Contraseña del rol {HUMAN_ROLE}: ")
    with psycopg.connect(host="127.0.0.1", port=dsn.get("port", "5432"), dbname=dsn.get("dbname", "trader_ia"),
                         user=HUMAN_ROLE, password=password, connect_timeout=5, require_auth="scram-sha-256",
                         options="-c search_path=pg_catalog,pg_temp") as conn:
        return human_decision(conn, tid, decision, getpass.getuser(), note, signals_fn=lambda c, sym: signals,
                              expected=expected)


def approve_cmd(tid: int) -> int:
    # La aprobación es humana: exige una terminal interactiva y escribir el par. Un script (o un agente) no puede.
    if not sys.stdin.isatty():
        print("La aprobación solo se hace a mano, desde una terminal interactiva.")
        return 1
    s = load_settings()
    p = _pending_one(s, tid)
    if p is None:
        print(f"La tesis #{tid} no está pendiente de confirmación (thesis pending).")
        return 1
    print(_describe(p))
    print(f"  revisor {p.get('reviewer_model')}: {_printable(p.get('review_reasons'))}")
    print("Es paper trading: dinero simulado. Aprobar no ejecuta todavía nada (la ejecución paper llega en la fase 6).")
    if input(f"Escribe el par ({p['symbol']}) para aprobar, o Intro para cancelar: ").strip() != p["symbol"]:
        print("Cancelado: no se ha aprobado nada.")
        return 1
    import psycopg
    try:
        ok, reasons = _human(s, tid, "approve", None, expected=p)
    except psycopg.OperationalError:
        print(f"No se pudo conectar como {HUMAN_ROLE}: contraseña incorrecta o rol sin configurar "
              "(README, «Confirmación humana»). No se ha aprobado nada.")
        return 1
    except psycopg.Error as e:
        print(f"La base de datos rechazó la aprobación ({type(e).__name__}). No se ha aprobado nada.")
        return 1
    for r in reasons:
        print(f"  ✗ {r}")
    print(f"Tesis #{tid} aprobada por ti." if ok else "No se ha aprobado.")
    return 0 if ok else 1


def reject_cmd(tid: int, note: str | None) -> int:
    import psycopg
    try:
        ok, reasons = _human(load_settings(), tid, "reject", note)
    except psycopg.Error as e:
        print(f"PostgreSQL no responde ({type(e).__name__}). No se ha rechazado.")
        return 1
    for r in reasons:
        print(f"  ✗ {r}")
    print(f"Tesis #{tid} rechazada." if ok else "No se ha rechazado.")
    return 0 if ok else 1


def _list_rows(s) -> list[dict]:
    import psycopg

    from .decision.store import list_theses
    with psycopg.connect(s.db_dsn, connect_timeout=5) as conn:
        return list_theses(conn)


def list_cmd() -> int:
    import psycopg
    try:
        rows = _list_rows(load_settings())
    except psycopg.Error as e:
        print(f"PostgreSQL no responde o falta aplicar db/thesis.sql ({type(e).__name__}).")
        return 1
    if not rows:
        print("No hay tesis todavía (thesis propose BTC/USDT).")
    for t in rows:
        print(f"#{t['id']} {str(t['created_at'])[:16]} · {t['symbol']} · {t['status']} · entrada {t['entry']:g} · "
              f"stop {t['stop']:g} · objetivo {t['take_profit'] or 0:g} · tamaño {t['size_pct']:.2%} · "
              f"riesgo {(t['risk_pct'] or 0):.2%} · confianza {t['confidence']:.0%} · caduca {str(t['expires_at'])[:16]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="thesis", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    sub.add_parser("ingest")
    sub.add_parser("index")
    p = sub.add_parser("search")
    p.add_argument("query")
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--since")
    p.add_argument("--category")
    p = sub.add_parser("research")
    p.add_argument("question")
    p.add_argument("--no-save", action="store_true")
    p = sub.add_parser("propose")
    p.add_argument("symbol")
    p.add_argument("--research", type=int)
    p.add_argument("--question")
    p.add_argument("--no-save", action="store_true")
    p.add_argument("--no-review", action="store_true")
    sub.add_parser("list")
    sub.add_parser("pending")
    for name in ("review", "approve", "reject"):
        p = sub.add_parser(name)
        p.add_argument("id", type=int)
        if name == "reject":
            p.add_argument("--note")
    args = parser.parse_args(argv)
    if args.command == "propose":
        return propose(args.symbol, args.question, args.research, save=not args.no_save, review=not args.no_review)
    if args.command == "list":
        return list_cmd()
    if args.command == "pending":
        return pending_cmd()
    if args.command == "review":
        return review_cmd(args.id)
    if args.command == "approve":
        return approve_cmd(args.id)
    if args.command == "reject":
        return reject_cmd(args.id, args.note)
    if args.command == "research":
        return research(args.question, save=not args.no_save)
    if args.command == "search":
        return search(args.query, args.k, args.since, args.category)
    return {"status": status, "ingest": ingest, "index": index}[args.command]()


if __name__ == "__main__":
    raise SystemExit(main())

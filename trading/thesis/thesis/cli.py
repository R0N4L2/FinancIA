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

Las fases siguientes añaden `pending`, `approve <id>` y `reject <id>` (confirmación humana).
"""
import argparse
import asyncio
import os
import re
import urllib.request

from .config import load_settings


def _db_ok(dsn: str) -> tuple[bool, str]:
    import psycopg
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn, conn.cursor() as cur:
            cur.execute("SELECT to_regclass('thesis.theses')")
            present = cur.fetchone()[0] is not None
        return True, "esquema thesis presente" if present else "falta el esquema: psql -d trader_ia -f db/thesis.sql"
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
    from .decision.signals import technical_snapshot
    from .decision.store import save_draft
    from .retrieval.agent import ResearchResult
    from .retrieval.store import load_research
    from .telemetry import init_tracing

    tracer = init_tracing(s.phoenix_endpoint)
    with psycopg.connect(s.db_dsn, connect_timeout=5, autocommit=True) as conn:
        try:
            signals = technical_snapshot(conn, symbol)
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


def propose(symbol: str, question: str | None, research_id: int | None, save: bool) -> int:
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
        print(f"No se ha ejecutado nada: la tesis caduca en {s.ttl_hours:g} h; el guard, el revisor y tu confirmación "
              "llegan en la fase 5.")
        return 0
    return 3 if d.status in ("no_trade", "skipped", "rejected") else 1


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
    sub.add_parser("list")
    args = parser.parse_args(argv)
    if args.command == "propose":
        return propose(args.symbol, args.question, args.research, save=not args.no_save)
    if args.command == "list":
        return list_cmd()
    if args.command == "research":
        return research(args.question, save=not args.no_save)
    if args.command == "search":
        return search(args.query, args.k, args.since, args.category)
    return {"status": status, "ingest": ingest, "index": index}[args.command]()


if __name__ == "__main__":
    raise SystemExit(main())

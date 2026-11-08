"""CLI del agente de tesis.

  thesis status    configuración, base de datos y trazas
  thesis ingest    contexto macro y noticias de World Intel MCP -> esquema intel
  thesis index     noticias -> embeddings (CocoIndex, incremental) -> índice híbrido (txtai)
  thesis search Q  búsqueda híbrida en la base de conocimiento (--k, --since AAAA-MM-DD, --category)

Las fases siguientes añaden `pending`, `approve <id>` y `reject <id>` (confirmación humana).
"""
import argparse
import asyncio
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
    args = parser.parse_args(argv)
    if args.command == "search":
        return search(args.query, args.k, args.since, args.category)
    return {"status": status, "ingest": ingest, "index": index}[args.command]()


if __name__ == "__main__":
    raise SystemExit(main())

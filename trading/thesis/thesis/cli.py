"""CLI del agente de tesis.

  thesis status    configuración, base de datos y trazas
  thesis ingest    contexto macro y noticias de World Intel MCP -> esquema intel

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="thesis", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["status", "ingest"])
    args = parser.parse_args(argv)
    return {"status": status, "ingest": ingest}[args.command]()


if __name__ == "__main__":
    raise SystemExit(main())

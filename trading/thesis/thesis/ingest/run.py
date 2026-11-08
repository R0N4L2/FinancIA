"""Orquesta la ingesta: llama a cada herramienta, normaliza y guarda. Un fallo no detiene al resto."""
from datetime import datetime, timezone

from ..log import get_logger
from . import normalize as n
from .store import save_news, save_observations

log = get_logger("thesis.ingest")

# herramienta -> (argumentos, normalizador)
TOOLS = {
    "intel_macro_signals": ({}, n.from_macro_signals),
    "intel_yield_curve": ({}, n.from_yield_curve),
    "intel_central_bank_rates": ({}, n.from_central_banks),
    "intel_net_liquidity": ({}, n.from_net_liquidity),
    "intel_market_quotes": ({}, n.from_market_quotes),
    "intel_crypto_quotes": ({"limit": 20}, n.from_crypto),
    "intel_news_feed": ({"category": "finance", "limit": 50}, n.from_news),
}


async def ingest(client, conn, schema: str = "intel", now: datetime | None = None, timeout: float = 120) -> dict:
    now = now or datetime.now(timezone.utc)
    report = {"observations": 0, "news": 0, "errors": {}, "stale": []}
    for name, (args, normalizer) in TOOLS.items():
        try:
            rows = normalizer(await client.call(name, args, timeout))
        except Exception as e:
            report["errors"][name] = type(e).__name__
            log.warning("herramienta fallida, se sigue con el resto", extra={"tool": name, "error": type(e).__name__})
            continue
        if name == "intel_news_feed":
            report["news"] += save_news(conn, rows, schema)
        else:
            report["observations"] += save_observations(conn, rows, schema)
            report["stale"] += [o.series for o in rows if n.is_stale(o, now)]
        conn.commit()
    if report["stale"]:
        log.warning("series caducadas: se guardan con su fecha real, no son datos actuales",
                    extra={"series": sorted(set(report["stale"]))})
    return report

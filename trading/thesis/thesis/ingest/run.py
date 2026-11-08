"""Orquesta la ingesta: llama a cada herramienta, normaliza y guarda. Un fallo no detiene al resto."""
from datetime import datetime, timezone

from ..log import get_logger
from . import normalize as n
from .rss import FEEDS, fetch as fetch_feed, parse_feed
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
}
# Noticias: World Intel no tiene categoría cripto; estas aportan contexto macro, energía, geopolítica y regulación
NEWS_CATEGORIES = ("finance", "energy", "geopolitics", "government")
NEWS_LIMIT = 30


async def ingest(client, conn, schema: str = "intel", now: datetime | None = None, timeout: float = 120,
                 feeds=FEEDS, fetch=fetch_feed) -> dict:
    now = now or datetime.now(timezone.utc)
    report = {"observations": 0, "news": 0, "errors": {}, "stale": []}
    calls = [(name, args, normalizer, None) for name, (args, normalizer) in TOOLS.items()]
    calls += [("intel_news_feed", {"category": c, "limit": NEWS_LIMIT}, n.from_news, c) for c in NEWS_CATEGORIES]
    for name, args, normalizer, category in calls:
        label = f"{name}:{category}" if category else name
        try:
            payload = await client.call(name, args, timeout)
            rows = normalizer(payload, category) if category else normalizer(payload)
        except Exception as e:
            report["errors"][label] = type(e).__name__
            log.warning("herramienta fallida, se sigue con el resto", extra={"tool": label, "error": type(e).__name__})
            continue
        if category:
            report["news"] += save_news(conn, rows, schema)
        else:
            report["observations"] += save_observations(conn, rows, schema)
            report["stale"] += [o.series for o in rows if n.is_stale(o, now)]
        conn.commit()
    for feed in feeds:   # noticias cripto y de bancos centrales (RSS propio)
        try:
            report["news"] += save_news(conn, parse_feed(await fetch(feed), feed.name, feed.category), schema)
            conn.commit()
        except Exception as e:
            report["errors"][f"rss:{feed.name}"] = type(e).__name__
            log.warning("feed fallido, se sigue con el resto", extra={"feed": feed.name, "error": type(e).__name__})
    if report["stale"]:
        log.warning("series caducadas: se guardan con su fecha real, no son datos actuales",
                    extra={"series": sorted(set(report["stale"]))})
    return report

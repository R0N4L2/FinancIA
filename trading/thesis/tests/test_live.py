"""Ingesta real contra el servidor World Intel y las APIs públicas. Solo con RUN_LIVE=1 (usa la red)."""
import os
from datetime import datetime, timezone

import psycopg
import pytest

from thesis.ingest.run import TOOLS
from thesis.ingest.world_intel import WorldIntelClient
from thesis.ingest import normalize as n

pytestmark = pytest.mark.skipif(os.getenv("RUN_LIVE") != "1", reason="usa la red: RUN_LIVE=1 para ejecutarlo")


@pytest.mark.asyncio
async def test_every_selected_tool_returns_normalizable_real_data():
    async with WorldIntelClient() as client:
        for name, (args, normalizer) in TOOLS.items():
            rows = normalizer(await client.call(name, args, timeout=120))
            assert rows, f"{name} no devolvió datos normalizables"
        from thesis.ingest.run import NEWS_CATEGORIES
        for c in NEWS_CATEGORIES:
            assert n.from_news(await client.call("intel_news_feed", {"category": c, "limit": 5}, 120), c), c
    now = datetime.now(timezone.utc)
    fresh = [o for o in rows if isinstance(o, n.Observation) and not n.is_stale(o, now)]
    assert isinstance(fresh, list)


@pytest.mark.asyncio
async def test_every_rss_feed_answers_with_news():
    from thesis.ingest.rss import FEEDS, fetch, parse_feed
    for feed in FEEDS:
        assert parse_feed(await fetch(feed), feed.name, feed.category), feed.name

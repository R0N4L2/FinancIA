"""Fuentes RSS propias: noticias cripto (las que ya usa FinancIA) y comunicados de bancos centrales.

World Intel MCP no trae noticias cripto ni comunicados oficiales; sin ellos la base de conocimiento no sirve para
tesis sobre BTC/ETH. Solo HTTPS, tamaño máximo por feed y enlaces http(s); el texto es dato, nunca instrucciones.
"""
import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone

import feedparser
import httpx

from .normalize import NewsItem, clean_text

MAX_BYTES = 2_000_000
USER_AGENT = "Mozilla/5.0 (compatible; thesis-ingest/0.1)"


@dataclass(frozen=True)
class Feed:
    name: str
    url: str
    category: str


FEEDS = (
    Feed("coindesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "crypto"),
    Feed("cointelegraph", "https://cointelegraph.com/rss", "crypto"),
    Feed("fed", "https://www.federalreserve.gov/feeds/press_all.xml", "central_bank"),
    Feed("ecb", "https://www.ecb.europa.eu/rss/press.html", "central_bank"),
)


def _published(entry) -> datetime | None:
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    return datetime(*t[:6], tzinfo=timezone.utc) if t else None


def parse_feed(raw: bytes, source: str, category: str) -> list[NewsItem]:
    if not raw:
        return []
    parsed = feedparser.parse(raw)
    seen, out = set(), []
    for e in parsed.entries:
        link, title = e.get("link"), clean_text(e.get("title"))
        if not (isinstance(link, str) and link.startswith(("https://", "http://")) and title):
            continue
        nid = hashlib.sha1(link.encode()).hexdigest()
        if nid in seen:
            continue
        seen.add(nid)
        out.append(NewsItem(nid, _published(e), source, category, title, link,
                            clean_text(e.get("summary") or e.get("description"))))
    return out


async def fetch(feed: Feed, timeout: float = 20) -> bytes:
    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout,
                                 headers={"User-Agent": USER_AGENT}) as client:
        async with client.stream("GET", feed.url) as resp:
            resp.raise_for_status()
            body = b""
            async for chunk in resp.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise ValueError(f"{feed.name}: feed demasiado grande")
            return body

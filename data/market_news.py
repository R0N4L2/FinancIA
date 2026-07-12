"""Noticias de mercados bursátiles (acciones, ETFs, mercado general).

Sin API key: yfinance ya trae noticias por ticker (Yahoo Finance), y Google News
RSS cubre búsquedas generales (S&P 500, un ticker, un sector, etc.).
"""

import httpx
import xml.etree.ElementTree as ET
import yfinance as yf
from datetime import timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote

_TIMEOUT = 10
_HEADERS = {"User-Agent": "Mozilla/5.0 (FinancIA/1.0)"}


def get_stock_news(ticker: str, limit: int = 10) -> list[dict]:
    """Noticias recientes de un ticker vía Yahoo Finance (yfinance)."""
    try:
        raw = yf.Ticker(ticker).news or []
        news = []
        for item in raw[:limit]:
            content = item.get("content", {})
            provider = content.get("provider") or {}
            url = (content.get("canonicalUrl") or {}).get("url") or (content.get("clickThroughUrl") or {}).get("url", "")
            news.append({
                "title": content.get("title", ""),
                "summary": content.get("summary", ""),
                "url": url,
                "source": provider.get("displayName", ""),
                "published": content.get("pubDate", ""),
            })
        return news
    except Exception as e:
        return [{"error": str(e)}]


def _parse_rss(xml_text: str, limit: int) -> list[dict]:
    root = ET.fromstring(xml_text)
    items = []
    for item in root.findall(".//item")[:limit]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date_raw = item.findtext("pubDate") or ""
        source_el = item.find("source")
        source = source_el.text if source_el is not None else ""
        try:
            published = parsedate_to_datetime(pub_date_raw).astimezone(timezone.utc).isoformat()
        except Exception:
            published = pub_date_raw
        items.append({"title": title, "url": link, "source": source, "published": published})
    return items


def get_market_news(query: str = "mercado bursátil", limit: int = 10) -> list[dict]:
    """Noticias generales de mercado vía Google News RSS — cualquier query: ticker, índice, sector."""
    try:
        url = f"https://news.google.com/rss/search?q={quote(query)}&hl=en-US&gl=US&ceid=US:en"
        r = httpx.get(url, headers=_HEADERS, timeout=_TIMEOUT, follow_redirects=True)
        return _parse_rss(r.text, limit)
    except Exception as e:
        return [{"error": str(e)}]

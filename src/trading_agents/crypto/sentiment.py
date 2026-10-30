"""Sentimiento cuantitativo de titulares cripto con un modelo local (CryptoBERT por defecto).

Complementa al analista de noticias (Claude): aquí no hay interpretación, solo un número por activo
calculado igual en cada ciclo. Requiere el extra opcional: `uv sync --extra sentiment`.
"""
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

import httpx

DEFAULT_MODEL = "ElKulako/cryptobert"
DEFAULT_FEEDS = [
    "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "https://cointelegraph.com/rss",
    "https://decrypt.co/feed",
]
# Nombres con los que aparece cada activo en titulares (sin distinguir mayúsculas).
# El ticker en mayúsculas siempre cuenta, así que cualquier otro activo funciona sin tocar esto.
ASSET_NAMES = {
    "BTC": ["bitcoin"], "ETH": ["ethereum", "ether"], "SOL": ["solana"], "XRP": ["ripple"],
    "BNB": ["binance coin"], "ADA": ["cardano"], "DOGE": ["dogecoin"], "AVAX": ["avalanche"],
    "DOT": ["polkadot"], "LINK": ["chainlink"], "LTC": ["litecoin"], "TON": ["toncoin"],
}
# Para poder cambiar a FinBERT u otro modelo con etiquetas positive/negative
LABELS = {"bullish": "bullish", "positive": "bullish", "bearish": "bearish", "negative": "bearish",
          "neutral": "neutral"}
MAX_FEED_BYTES = 2_000_000
MAX_TITLE_CHARS = 160

Classifier = Callable[[list[str]], list[dict[str, float]]]
_pipeline: tuple[str, Classifier] | None = None


class SentimentUnavailable(RuntimeError):
    pass


def match_symbols(title: str, symbols: list[str]) -> list[str]:
    matched = []
    for sym in symbols:
        base = sym.split("/")[0].upper()
        names = ASSET_NAMES.get(base, [])
        if re.search(rf"\b{re.escape(base)}\b", title) or any(
                re.search(rf"\b{re.escape(n)}\b", title, re.IGNORECASE) for n in names):
            matched.append(sym)
    return matched


def _clean(title: str) -> str:
    # Los titulares acaban en prompts de Claude: una sola línea, sin caracteres de control
    return " ".join("".join(ch if ch.isprintable() else " " for ch in title).split())[:MAX_TITLE_CHARS]


def parse_rss(xml: str | bytes, source: str, now: datetime | None = None, max_age_hours: int = 48) -> list[dict]:
    """Titulares de un feed RSS. Se descartan los que no tienen fecha, son viejos o vienen del futuro."""
    now = now or datetime.now(timezone.utc)
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    items = []
    for item in root.iter("item"):
        title = _clean(item.findtext("title") or "")
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError):
            continue
        if published.tzinfo is None:  # "-0000" o sin zona: se asume UTC
            published = published.replace(tzinfo=timezone.utc)
        if not title or not now - timedelta(hours=max_age_hours) <= published <= now + timedelta(hours=1):
            continue
        items.append({"title": title, "source": source, "published": published.isoformat()})
    return items


def _download(url: str) -> bytes:
    """Descarga en streaming y corta si el feed supera MAX_FEED_BYTES, sin cargarlo entero en memoria."""
    chunks, size = [], 0
    with httpx.stream("GET", url, timeout=15, follow_redirects=True,
                      headers={"User-Agent": "trading-agents/0.1"}) as r:
        r.raise_for_status()
        for chunk in r.iter_bytes():
            size += len(chunk)
            if size > MAX_FEED_BYTES:
                raise ValueError(f"Feed demasiado grande: {url}")
            chunks.append(chunk)
    return b"".join(chunks)


def fetch_headlines(feeds: list[str], max_age_hours: int = 48) -> list[dict]:
    """Descarga los feeds RSS; un feed caído se omite. Quita titulares repetidos entre fuentes."""
    seen, headlines = set(), []
    for url in feeds:
        try:
            content = _download(url)
        except (httpx.HTTPError, ValueError):
            continue
        for h in parse_rss(content, source=httpx.URL(url).host, max_age_hours=max_age_hours):
            key = h["title"].lower()
            if key not in seen:
                seen.add(key)
                headlines.append(h)
    return headlines


def load_classifier(model: str = DEFAULT_MODEL) -> Classifier:
    """Carga el modelo una sola vez por proceso (la primera vez lo descarga de Hugging Face)."""
    global _pipeline
    if _pipeline and _pipeline[0] == model:
        return _pipeline[1]
    try:
        from transformers import pipeline
    except ImportError as e:
        raise SentimentUnavailable(
            "Falta transformers/torch para el sentimiento local. Instala con: uv sync --extra sentiment") from e

    pipe = pipeline("text-classification", model=model, top_k=None, truncation=True, max_length=128)

    def classify(texts: list[str]) -> list[dict[str, float]]:
        return [{LABELS.get(x["label"].lower(), x["label"].lower()): x["score"] for x in row}
                for row in pipe(texts, batch_size=16)]

    _pipeline = (model, classify)
    return classify


def _summary(rows: list[tuple[dict, dict[str, float]]], top: int = 0) -> dict:
    if not rows:
        return {"headlines": 0, "score": None}
    scored = [(h, p, p.get("bullish", 0) - p.get("bearish", 0), max(p, key=p.get)) for h, p in rows]
    out = {"headlines": len(scored),
           "score": round(sum(x[2] for x in scored) / len(scored), 3),
           **{lbl: sum(1 for x in scored if x[3] == lbl) for lbl in ("bullish", "neutral", "bearish")}}
    if top:
        strongest = sorted(scored, key=lambda x: abs(x[2]), reverse=True)[:top]
        out["top"] = [{"title": h["title"], "label": lbl, "score": round(sc, 2)} for h, _, sc, lbl in strongest]
    return out


def aggregate(headlines: list[dict], probs: list[dict[str, float]], symbols: list[str]) -> dict:
    rows = list(zip(headlines, probs))
    return {
        "market": _summary(rows),
        "by_symbol": {sym: _summary([r for r in rows if sym in match_symbols(r[0]["title"], symbols)], top=3)
                      for sym in symbols},
    }


def get_social_sentiment(symbols: list[str], model: str = DEFAULT_MODEL, feeds: list[str] | None = None,
                         headlines: list[dict] | None = None, classifier: Classifier | None = None) -> dict:
    classifier = classifier or load_classifier(model)  # antes de descargar: si falta el extra, no hay nada que hacer
    headlines = fetch_headlines(feeds or DEFAULT_FEEDS) if headlines is None else headlines
    if not headlines:
        raise SentimentUnavailable("No se pudo leer ningún titular de los feeds RSS")
    return {
        "model": model,
        "method": "score = media de P(alcista) - P(bajista) por titular, de -1 a 1; titulares de las últimas 48 h",
        **aggregate(headlines, classifier([h["title"] for h in headlines]), symbols),
    }

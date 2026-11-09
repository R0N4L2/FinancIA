"""Normaliza respuestas de World Intel MCP al esquema común: observaciones fechadas y noticias.

Reglas: nunca se inventa un valor (un campo nulo o no numérico se omite), cada observación conserva la fecha
real que describe (no la de descarga) y el texto de las noticias se limpia y se trata como dato, nunca como
instrucción. Una respuesta malformada da una lista vacía, no una excepción.
"""
import hashlib
import html
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

MAX_TEXT = 2000
# Antigüedad máxima antes de considerar un dato caducado, por familia de serie
MAX_AGE = {"cb.": timedelta(days=120), "liquidity.": timedelta(days=21)}
DEFAULT_MAX_AGE = timedelta(days=3)


@dataclass(frozen=True)
class Observation:
    series: str
    observed_at: datetime
    value: float
    unit: str
    source: str
    meta: dict = field(default_factory=dict)


@dataclass(frozen=True)
class NewsItem:
    id: str
    published_at: datetime | None
    source: str
    category: str
    title: str
    link: str
    summary: str


def is_stale(o: Observation, now: datetime) -> bool:
    limit = next((age for prefix, age in MAX_AGE.items() if o.series.startswith(prefix)), DEFAULT_MAX_AGE)
    return now - o.observed_at > limit


def clean_text(text) -> str:
    if not isinstance(text, str):
        return ""
    text = html.unescape(text)   # primero desescapar: si no, "&lt;/x&gt;" sobreviviría como etiqueta literal
    text = re.sub(r"<[^>]*$", " ", re.sub(r"<[^>]+>", " ", text))   # también una etiqueta cortada al final
    return re.sub(r"\s+", " ", text).strip()[:MAX_TEXT]


def _num(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _ts(v) -> datetime | None:
    if not isinstance(v, str) or not v:
        return None
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _obs(series, when, value, unit, source, **meta) -> list[Observation]:
    v = _num(value)
    return [Observation(series, when, v, unit, source or "world-intel", meta)] if (v is not None and when) else []


def _dict(payload, key):
    return payload.get(key) if isinstance(payload, dict) and isinstance(payload.get(key), (dict, list)) else None


def from_macro_signals(payload) -> list[Observation]:
    sig = _dict(payload, "signals")
    if not isinstance(sig, dict):
        return []
    when = _ts(payload.get("timestamp"))
    spec = [("fear_greed", "value", "macro.fear_greed", "index"), ("dxy", "price", "macro.dxy", "index"),
            ("vix", "price", "macro.vix", "index"), ("gold", "price", "macro.gold", "USD/oz"),
            ("treasury_10y", "price", "rates.us10y", "pct"),
            ("btc_dominance", "btc_dominance_pct", "crypto.btc_dominance", "pct")]
    out = []
    for key, field_, series, unit in spec:
        d = sig.get(key)
        if isinstance(d, dict):
            out += _obs(series, when, d.get(field_), unit, d.get("source"))
    return out


def from_yield_curve(payload) -> list[Observation]:
    if not isinstance(payload, dict):
        return []
    when, src = _ts(payload.get("fetched_at")), payload.get("yields_source") or payload.get("source")
    out = []
    for y in payload.get("yields") or []:
        if isinstance(y, dict) and isinstance(y.get("maturity"), str):
            out += _obs(f"rates.us{y['maturity'].lower()}", when, y.get("rate"), "pct", src)
    out += _obs("spread.us2s10s", when, payload.get("spread_2s10s"), "pct", src)
    out += _obs("spread.us3m10y", when, payload.get("spread_3m10y"), "pct", src)
    if isinstance(payload.get("inverted"), bool):
        out += _obs("curve.inverted", when, float(payload["inverted"]), "flag", src)
    return out


def from_net_liquidity(payload) -> list[Observation]:
    latest = _dict(payload, "latest")
    if not isinstance(latest, dict):
        return []
    when, src = _ts(latest.get("observed_at")), payload.get("source")
    return (_obs("liquidity.us_net", when, latest.get("value"), "USD bn", src)
            + _obs("liquidity.fed_assets", when, latest.get("fed_total_assets"), "USD bn", src)
            + _obs("liquidity.tga", when, latest.get("treasury_general_account"), "USD bn", src)
            + _obs("liquidity.reverse_repo", when, latest.get("reverse_repo"), "USD bn", src))


def from_central_banks(payload) -> list[Observation]:
    out = []
    for r in _dict(payload, "rates") or []:
        if isinstance(r, dict) and isinstance(r.get("country"), str):
            out += _obs(f"cb.{r['country'].lower()}.policy_rate", _ts(r.get("as_of")), r.get("rate"), "pct",
                        r.get("source"), bank=r.get("bank"), label=r.get("label"))
    return out


def from_market_quotes(payload) -> list[Observation]:
    when = _ts(payload.get("timestamp")) if isinstance(payload, dict) else None
    out = []
    for q in _dict(payload, "quotes") or []:
        if isinstance(q, dict) and isinstance(q.get("symbol"), str):
            name = re.sub(r"[^a-z0-9]", "", q["symbol"].lower())
            out += _obs(f"index.{name}", when, q.get("price"), q.get("currency") or "pts", payload.get("source"),
                        change_pct=_num(q.get("change_pct")))
    return out


def from_crypto(payload) -> list[Observation]:
    when = _ts(payload.get("timestamp")) if isinstance(payload, dict) else None
    out = []
    for c in _dict(payload, "coins") or []:
        if isinstance(c, dict) and isinstance(c.get("symbol"), str):
            sym = re.sub(r"[^a-z0-9]", "", c["symbol"].lower())
            src = payload.get("source")
            out += _obs(f"crypto.{sym}.price", when, c.get("current_price"), "USD", src,
                        change_24h_pct=_num(c.get("price_change_percentage_24h")))
            out += _obs(f"crypto.{sym}.market_cap", when, c.get("market_cap"), "USD", src)
    return out


def from_news(payload, default_category: str = "general") -> list[NewsItem]:
    seen, out = set(), []
    for it in _dict(payload, "items") or []:
        if not isinstance(it, dict):
            continue
        link, title = it.get("link"), clean_text(it.get("title"))
        if not (isinstance(link, str) and link.startswith(("http://", "https://")) and title):
            continue
        nid = hashlib.sha1(link.encode()).hexdigest()
        if nid in seen:
            continue
        seen.add(nid)
        out.append(NewsItem(nid, _ts(it.get("published")), clean_text(it.get("source")) or "rss",
                            clean_text(it.get("category")) or default_category, title, link, clean_text(it.get("summary"))))
    return out

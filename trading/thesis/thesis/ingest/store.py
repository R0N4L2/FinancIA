"""Guarda observaciones y noticias en PostgreSQL (esquema intel). Idempotente: repetir no duplica."""
import json
import re

from .normalize import NewsItem, Observation

_SCHEMA = re.compile(r"^[a-z_]+$")


def _schema(name: str) -> str:
    if not _SCHEMA.match(name):
        raise ValueError(f"esquema no válido: {name}")
    return name


def save_observations(conn, obs: list[Observation], schema: str = "intel") -> int:
    s, inserted = _schema(schema), 0
    with conn.cursor() as cur:
        for o in obs:
            cur.execute(f"INSERT INTO {s}.observations (series, observed_at, value, unit, source, meta) "
                        f"VALUES (%s, %s, %s, %s, %s, %s::jsonb) ON CONFLICT DO NOTHING",
                        (o.series, o.observed_at, o.value, o.unit, o.source, json.dumps(o.meta)))
            inserted += cur.rowcount
    return inserted


def save_news(conn, items: list[NewsItem], schema: str = "intel") -> int:
    s, inserted = _schema(schema), 0
    with conn.cursor() as cur:
        for n in items:
            cur.execute(f"INSERT INTO {s}.news (id, published_at, source, category, title, link, summary) "
                        f"VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                        (n.id, n.published_at, n.source, n.category, n.title, n.link, n.summary))
            inserted += cur.rowcount
    return inserted

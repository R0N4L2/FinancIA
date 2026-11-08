"""Base de conocimiento: lógica pura (texto, hash, plan de sincronización) y DSN."""
from datetime import datetime, timezone

import pytest

from thesis.knowledge.common import content_hash, news_text, pg_kwargs, plan_sync, sqlalchemy_url


def test_news_text_joins_title_and_summary_and_limits_length():
    assert news_text("Fed holds rates", "Powell says cuts later.") == "Fed holds rates\n\nPowell says cuts later."
    assert news_text("Solo título", "") == "Solo título"
    assert len(news_text("t", "x" * 10_000)) <= 1500


def test_content_hash_changes_only_with_the_text():
    assert content_hash("a") == content_hash("a") and content_hash("a") != content_hash("b")
    assert len(content_hash("a")) == 40


def test_plan_sync_upserts_new_and_changed_and_deletes_removed():
    current = {"a": "h1", "b": "h2-nuevo", "c": "h3"}
    indexed = {"a": "h1", "b": "h2", "d": "h4"}
    upsert, delete = plan_sync(current, indexed)
    assert sorted(upsert) == ["b", "c"] and delete == ["d"]


def test_plan_sync_nothing_to_do():
    assert plan_sync({"a": "h"}, {"a": "h"}) == ([], [])


@pytest.mark.parametrize("dsn, expected", [
    ("dbname=trader_ia", {"database": "trader_ia", "host": "/var/run/postgresql"}),
    ("dbname=x host=/tmp user=bob", {"database": "x", "host": "/tmp", "user": "bob"}),
])
def test_pg_kwargs_from_libpq_dsn(dsn, expected):
    assert pg_kwargs(dsn) == expected


def test_sqlalchemy_url_pins_schema_and_keeps_public_for_pgvector_types():
    url = sqlalchemy_url("dbname=trader_ia", schema="knowledge_search")
    assert url.startswith("postgresql+psycopg:///trader_ia?host=/var/run/postgresql")
    assert "search_path%3Dknowledge_search%2Cpublic" in url


def test_sqlalchemy_url_rejects_unsafe_schema():
    with pytest.raises(ValueError):
        sqlalchemy_url("dbname=trader_ia", schema="x; DROP")

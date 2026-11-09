"""Fuentes RSS propias (cripto y bancos centrales), con copias reales de los feeds (2026-11-08)."""
from pathlib import Path

import pytest

from thesis.ingest.rss import FEEDS, parse_feed

FIX = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("name, category", [("coindesk", "crypto"), ("cointelegraph", "crypto"),
                                            ("fed", "central_bank"), ("ecb", "central_bank")])
def test_real_feeds_parse_into_clean_news(name, category):
    items = parse_feed((FIX / f"rss_{name}.xml").read_bytes(), source=name, category=category)
    assert items, name
    for it in items:
        assert it.category == category and it.source == name
        assert it.link.startswith("https://") and it.title and "<" not in it.summary
        assert len(it.id) == 40
    assert len({i.id for i in items}) == len(items)


def test_crypto_feeds_actually_talk_about_crypto():
    items = parse_feed((FIX / "rss_cointelegraph.xml").read_bytes(), source="cointelegraph", category="crypto")
    text = " ".join(f"{i.title} {i.summary}".lower() for i in items)
    assert any(w in text for w in ("bitcoin", "crypto", "ether", "btc"))


@pytest.mark.parametrize("bad", [b"", b"no es xml", b"<rss><channel><item><title>sin enlace</title></item></channel></rss>"])
def test_broken_or_unsafe_feeds_give_no_items(bad):
    assert parse_feed(bad, source="x", category="crypto") == []


def test_javascript_links_are_rejected():
    xml = (b"<rss><channel><item><title>t</title><link>javascript:alert(1)</link></item>"
           b"<item><title>ok</title><link>https://ok.test/a</link></item></channel></rss>")
    assert [i.link for i in parse_feed(xml, source="x", category="crypto")] == ["https://ok.test/a"]


def test_configured_feeds_are_https_and_categorised():
    assert {f.category for f in FEEDS} == {"crypto", "central_bank"}
    assert all(f.url.startswith("https://") for f in FEEDS)

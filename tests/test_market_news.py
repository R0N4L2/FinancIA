from data.market_news import _parse_rss

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
  <title>Sample Feed</title>
  <item>
    <title>Bitcoin hits new high</title>
    <link>https://example.com/btc-high</link>
    <pubDate>Mon, 01 Jan 2024 12:00:00 GMT</pubDate>
    <source>Example News</source>
  </item>
  <item>
    <title>Ethereum upgrade announced</title>
    <link>https://example.com/eth-upgrade</link>
    <pubDate>Tue, 02 Jan 2024 08:30:00 GMT</pubDate>
  </item>
  <item>
    <title>Unrelated market news</title>
    <link>https://example.com/unrelated</link>
    <pubDate>not a real date</pubDate>
  </item>
</channel>
</rss>
"""


def test_parse_rss_extracts_fields():
    items = _parse_rss(SAMPLE_RSS, limit=10)
    assert len(items) == 3
    assert items[0]["title"] == "Bitcoin hits new high"
    assert items[0]["url"] == "https://example.com/btc-high"
    assert items[0]["source"] == "Example News"
    assert items[0]["published"] == "2024-01-01T12:00:00+00:00"


def test_parse_rss_missing_source_defaults_to_empty():
    items = _parse_rss(SAMPLE_RSS, limit=10)
    assert items[1]["source"] == ""


def test_parse_rss_unparseable_date_falls_back_to_raw():
    items = _parse_rss(SAMPLE_RSS, limit=10)
    assert items[2]["published"] == "not a real date"


def test_parse_rss_respects_limit():
    items = _parse_rss(SAMPLE_RSS, limit=1)
    assert len(items) == 1
    assert items[0]["title"] == "Bitcoin hits new high"


def test_parse_rss_empty_channel():
    empty = "<rss version='2.0'><channel></channel></rss>"
    assert _parse_rss(empty, limit=10) == []

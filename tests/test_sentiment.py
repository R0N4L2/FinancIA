import data.sentiment as sentiment


class _FakeResponse:
    def __init__(self, json_data=None, text=""):
        self._json_data = json_data
        self.text = text

    def json(self):
        return self._json_data


_COINDESK_RSS = """<?xml version="1.0"?>
<rss><channel>
  <item>
    <title>Bitcoin Rally Continues as ETF Inflows Surge</title>
    <link>https://coindesk.example/btc-rally</link>
    <pubDate>Mon, 01 Jan 2024 10:00:00 GMT</pubDate>
  </item>
  <item>
    <title>Ethereum Layer 2 Adoption Grows</title>
    <link>https://coindesk.example/eth-l2</link>
    <pubDate>Mon, 01 Jan 2024 09:00:00 GMT</pubDate>
  </item>
</channel></rss>
"""

_COINTELEGRAPH_RSS = """<?xml version="1.0"?>
<rss><channel>
  <item>
    <title>Bitcoin Rally Continues as ETF Inflows Surge</title>
    <link>https://cointelegraph.example/btc-rally-dup</link>
    <pubDate>Tue, 02 Jan 2024 08:00:00 GMT</pubDate>
  </item>
  <item>
    <title>Bitcoin Miners Report Record Revenue</title>
    <link>https://cointelegraph.example/btc-miners</link>
    <pubDate>Wed, 03 Jan 2024 08:00:00 GMT</pubDate>
  </item>
</channel></rss>
"""


def _fake_get(url, headers=None, timeout=None, follow_redirects=None):
    if "cryptopanic" in url:
        return _FakeResponse(json_data={"results": [
            {
                "title": "Bitcoin Breaks Resistance Level",
                "url": "https://cryptopanic.example/btc-resistance",
                "source": {"title": "CryptoPanic"},
                "published_at": "2024-01-04T08:00:00Z",
                "votes": {"positive": 5, "negative": 1, "important": 2},
            },
        ]})
    if "coindesk" in url:
        return _FakeResponse(text=_COINDESK_RSS)
    if "cointelegraph" in url:
        return _FakeResponse(text=_COINTELEGRAPH_RSS)
    raise AssertionError(f"unexpected URL in test: {url}")


def test_get_crypto_news_multi_dedupes_by_title(monkeypatch):
    monkeypatch.setattr(sentiment.httpx, "get", _fake_get)
    news = sentiment.get_crypto_news_multi("BTC", limit=20)

    titles = [item["title"] for item in news]
    assert titles.count("Bitcoin Rally Continues as ETF Inflows Surge") == 1


def test_get_crypto_news_multi_filters_by_keyword(monkeypatch):
    monkeypatch.setattr(sentiment.httpx, "get", _fake_get)
    news = sentiment.get_crypto_news_multi("BTC", limit=20)

    titles = {item["title"] for item in news}
    assert "Ethereum Layer 2 Adoption Grows" not in titles  # no matchea keywords de BTC


def test_get_crypto_news_multi_sorts_newest_first(monkeypatch):
    monkeypatch.setattr(sentiment.httpx, "get", _fake_get)
    news = sentiment.get_crypto_news_multi("BTC", limit=20)

    published_dates = [item["published"] for item in news]
    assert published_dates == sorted(published_dates, reverse=True)
    assert news[0]["title"] == "Bitcoin Breaks Resistance Level"  # 2024-01-04, la más reciente


def test_get_crypto_news_multi_respects_limit(monkeypatch):
    monkeypatch.setattr(sentiment.httpx, "get", _fake_get)
    news = sentiment.get_crypto_news_multi("BTC", limit=2)
    assert len(news) == 2


def test_get_crypto_news_multi_handles_source_error(monkeypatch):
    def _erroring_get(url, headers=None, timeout=None, follow_redirects=None):
        if "cryptopanic" in url:
            raise ConnectionError("boom")
        return _fake_get(url, headers, timeout, follow_redirects)

    monkeypatch.setattr(sentiment.httpx, "get", _erroring_get)
    news = sentiment.get_crypto_news_multi("BTC", limit=20)
    # el error de una fuente no debe tumbar el resto de fuentes
    assert any(item["title"] == "Bitcoin Rally Continues as ETF Inflows Surge" for item in news)

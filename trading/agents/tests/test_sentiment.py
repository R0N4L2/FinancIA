from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import pytest

from trading_agents.crypto import agents, graph, sentiment
from trading_agents.crypto.config import CryptoSettings
from trading_agents.crypto.broker import CryptoPaperBroker
from trading_agents.crypto.memory import Memory
from trading_agents.crypto.models import RiskReview, TechnicalReport, TraderPlan

SYMS = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
NOW = datetime(2026, 10, 29, 12, tzinfo=timezone.utc)


def rss(*items: tuple[str, datetime]) -> str:
    body = "".join(f"<item><title>{t}</title><pubDate>{format_datetime(d)}</pubDate></item>" for t, d in items)
    return f'<?xml version="1.0"?><rss><channel><title>Feed</title>{body}</channel></rss>'


def fake_classifier(texts: list[str]) -> list[dict[str, float]]:
    # "surge" -> alcista, "hack" -> bajista, el resto neutral
    out = []
    for t in texts:
        low = t.lower()
        if "surge" in low:
            out.append({"bullish": 0.8, "neutral": 0.15, "bearish": 0.05})
        elif "hack" in low:
            out.append({"bullish": 0.1, "neutral": 0.1, "bearish": 0.8})
        else:
            out.append({"bullish": 0.2, "neutral": 0.6, "bearish": 0.2})
    return out


@pytest.mark.parametrize("title, expected", [
    ("Bitcoin ETF inflows hit record", ["BTC/USDT"]),
    ("Ether and Solana rally as BTC stalls", ["BTC/USDT", "ETH/USDT", "SOL/USDT"]),
    ("Solar energy miners expand", []),
    ("SOL jumps 10%", ["SOL/USDT"]),
    ("Ethereum's Pectra upgrade ships", ["ETH/USDT"]),
])
def test_match_symbols(title, expected):
    assert sentiment.match_symbols(title, SYMS) == expected


def test_match_symbols_unknown_asset_uses_ticker():
    assert sentiment.match_symbols("DOGE pumps after Musk tweet", ["DOGE/USDT"]) == ["DOGE/USDT"]


def test_parse_rss_filters_old_and_empty_items():
    xml = rss(("Bitcoin surges", NOW - timedelta(hours=2)),
              ("Old news", NOW - timedelta(days=5)),
              ("  ", NOW))
    items = sentiment.parse_rss(xml, source="coindesk", now=NOW, max_age_hours=48)
    assert [i["title"] for i in items] == ["Bitcoin surges"] and items[0]["source"] == "coindesk"


def test_parse_rss_handles_naive_future_and_undated_items():
    xml = ('<rss><channel>'
           '<item><title>Naive zone</title><pubDate>Thu, 29 Oct 2026 10:00:00 -0000</pubDate></item>'
           '<item><title>From the future</title><pubDate>Fri, 30 Oct 2026 12:00:00 +0000</pubDate></item>'
           '<item><title>No date</title></item>'
           '<item><title>Line\n  break\there</title><pubDate>Thu, 29 Oct 2026 11:00:00 +0000</pubDate></item>'
           '</channel></rss>')
    items = sentiment.parse_rss(xml.encode(), source="x", now=NOW)
    assert [i["title"] for i in items] == ["Naive zone", "Line break here"]


def test_get_social_sentiment_checks_model_before_fetching(monkeypatch):
    def no_fetch(*a):
        raise AssertionError("no debe descargar feeds si no hay modelo")
    monkeypatch.setattr(sentiment, "fetch_headlines", no_fetch)
    monkeypatch.setattr(sentiment, "load_classifier",
                        lambda m: (_ for _ in ()).throw(sentiment.SentimentUnavailable("sin modelo")))
    with pytest.raises(sentiment.SentimentUnavailable):
        sentiment.get_social_sentiment(SYMS)


def test_parse_rss_invalid_xml_returns_empty():
    assert sentiment.parse_rss("<not xml", source="x", now=NOW) == []


def test_aggregate_scores_per_symbol_and_market():
    headlines = [{"title": "Bitcoin surges to new high", "source": "a"},
                 {"title": "Solana exchange hack drains funds", "source": "b"},
                 {"title": "Bitcoin miners report earnings", "source": "c"},
                 {"title": "Fed holds rates", "source": "d"}]
    result = sentiment.aggregate(headlines, fake_classifier([h["title"] for h in headlines]), SYMS)

    btc = result["by_symbol"]["BTC/USDT"]
    assert btc["headlines"] == 2 and btc["bullish"] == 1 and btc["neutral"] == 1
    assert btc["score"] == pytest.approx((0.75 + 0.0) / 2, abs=1e-3)
    assert btc["top"][0]["title"] == "Bitcoin surges to new high" and btc["top"][0]["label"] == "bullish"

    assert result["by_symbol"]["SOL/USDT"]["score"] == pytest.approx(-0.7, abs=1e-3)
    assert result["by_symbol"]["ETH/USDT"] == {"headlines": 0, "score": None}
    assert result["market"]["headlines"] == 4


def test_get_social_sentiment_with_injected_sources():
    result = sentiment.get_social_sentiment(
        SYMS, headlines=[{"title": "Ethereum surges", "source": "x"}], classifier=fake_classifier)
    assert result["model"] == sentiment.DEFAULT_MODEL
    assert result["by_symbol"]["ETH/USDT"]["bullish"] == 1


def test_get_social_sentiment_without_headlines_raises():
    with pytest.raises(sentiment.SentimentUnavailable):
        sentiment.get_social_sentiment(SYMS, headlines=[], classifier=fake_classifier)


def test_load_classifier_without_transformers_gives_install_hint(monkeypatch):
    monkeypatch.setattr(sentiment, "_pipeline", None)
    monkeypatch.setitem(__import__("sys").modules, "transformers", None)
    with pytest.raises(sentiment.SentimentUnavailable, match="--extra sentiment"):
        sentiment.load_classifier("any/model")


# ── integración con el grafo ────────────────────────────────────────────────

@pytest.fixture
def s(tmp_path: Path) -> CryptoSettings:
    return CryptoSettings(model="claude-opus-5-5", exchange_id="binance", symbols=SYMS, timeframe="4h",
                          use_news=False, initial_cash=10_000, fee_pct=0.001, slippage_pct=0.0005,
                          max_position_pct=0.10, max_total_exposure_pct=0.25, max_daily_loss_pct=0.03,
                          min_confidence=0.6, stop_loss_atr=2.0, take_profit_atr=4.0, min_order_usd=10,
                          reflect_every=99, data_dir=tmp_path, use_sentiment=True)


def _mock_pipeline(monkeypatch, seen: dict):
    monkeypatch.setattr(graph, "make_exchange", lambda _id: None)
    monkeypatch.setattr(graph, "get_snapshot", lambda ex, sym, tf: {"symbol": sym, "price": 100.0, "atr": 5.0,
                                                                    "atr_pct": 5.0, "change_24h_pct": 1})
    monkeypatch.setattr(graph, "get_market_context", lambda syms: {"fear_greed_index": 50})

    def tech(s, snapshots, context):
        seen["context"] = context
        return TechnicalReport(views=[], market_regime="x")
    monkeypatch.setattr(agents, "technical_analyst", tech)
    monkeypatch.setattr(agents, "news_analyst", lambda *a: "")
    monkeypatch.setattr(agents, "bull_researcher", lambda *a: "")
    monkeypatch.setattr(agents, "bear_researcher", lambda *a: "")
    monkeypatch.setattr(agents, "trader", lambda *a: TraderPlan(decisions=[], summary=""))
    monkeypatch.setattr(agents, "risk_manager", lambda *a: RiskReview(orders=[], summary=""))


def _run(s):
    broker = CryptoPaperBroker(s.state_file, s.initial_cash, s.fee_pct, s.slippage_pct, 2.0, 4.0)
    return graph.build_crypto_graph(s, broker, Memory(s.memory_file), dry_run=True).invoke({})


def test_graph_adds_sentiment_to_context(s, monkeypatch):
    seen: dict = {}
    _mock_pipeline(monkeypatch, seen)
    monkeypatch.setattr(graph, "get_social_sentiment", lambda syms, model, feeds: {"market": {"score": 0.3}})
    state = _run(s)
    assert seen["context"]["headline_sentiment"] == {"market": {"score": 0.3}}
    assert seen["context"]["fear_greed_index"] == 50 and state["errors"] == []


def test_graph_sentiment_failure_is_reported_not_fatal(s, monkeypatch):
    seen: dict = {}
    _mock_pipeline(monkeypatch, seen)

    def boom(*a):
        raise sentiment.SentimentUnavailable("sin transformers")
    monkeypatch.setattr(graph, "get_social_sentiment", boom)
    state = _run(s)
    assert "headline_sentiment" not in seen["context"]
    assert any("sin transformers" in e for e in state["errors"])

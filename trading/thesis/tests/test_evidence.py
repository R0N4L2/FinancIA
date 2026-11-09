"""Calificación de la evidencia: la decide el código, no el modelo que investiga."""
from datetime import datetime, timedelta, timezone

from thesis.retrieval.evidence import Criteria, Evidence, cited_refs, grade

NOW = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)


def news(ref, source="coindesk", score=0.8, days=1):
    return Evidence(ref, "news", source, NOW - timedelta(days=days), "titular", score=score)


def market(ref="C1", stale=False):
    return Evidence(ref, "market", "market.ohlcv", NOW, "BTC/USDT 1h", stale=stale)


def test_enough_fresh_diverse_news_plus_market_is_sufficient():
    g = grade([news("N1"), news("N2", source="fed"), market()], Criteria(), NOW)
    assert g.sufficient and g.reasons == ()


def test_weak_evidence_explains_every_gap():
    g = grade([news("N1", score=0.1), news("N2", days=30, source="fed")], Criteria(min_score=0.5), NOW)
    assert not g.sufficient
    text = " ".join(g.reasons)
    assert "relevantes" in text and "mercado" in text


def test_single_source_is_not_enough():
    g = grade([news("N1"), news("N2"), market()], Criteria(), NOW)
    assert not g.sufficient and any("fuentes distintas" in r for r in g.reasons)


def test_old_news_only_is_not_fresh():
    g = grade([news("N1", days=20), news("N2", source="fed", days=20), market()], Criteria(), NOW)
    assert not g.sufficient and any("reciente" in r for r in g.reasons)


def test_stale_data_never_counts():
    g = grade([news("N1"), news("N2", source="fed"), market(stale=True)], Criteria(), NOW)
    assert not g.sufficient and any("mercado" in r for r in g.reasons)


def test_market_can_be_optional():
    assert grade([news("N1"), news("N2", source="fed")], Criteria(require_market=False), NOW).sufficient


def test_cited_refs_are_extracted_in_order_without_duplicates():
    assert cited_refs("BTC cae [N2] tras el hackeo [N1][C1]; ver [N2] y [X9]") == ["N2", "N1", "C1"]


def test_old_relevant_news_do_not_count_even_with_one_fresh():
    g = grade([news("N1", days=400), news("N2", source="fed", days=400), news("N3", source="ecb"), market()],
              Criteria(), NOW)
    assert not g.sufficient and any("recientes" in r for r in g.reasons)

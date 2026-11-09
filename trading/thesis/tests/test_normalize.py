"""Normalización de respuestas reales de World Intel MCP (guardadas el 2026-11-08) al esquema común."""
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from thesis.ingest.normalize import (NewsItem, Observation, clean_text, from_central_banks, from_crypto,
                                     from_macro_signals, from_market_quotes, from_net_liquidity, from_news,
                                     from_yield_curve, is_stale)

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 11, 8, 5, 0, tzinfo=timezone.utc)


def load(name: str) -> dict:
    return json.loads((FIX / f"{name}.json").read_text())


def by_series(obs: list[Observation]) -> dict[str, Observation]:
    return {o.series: o for o in obs}


def test_macro_signals():
    o = by_series(from_macro_signals(load("intel_macro_signals")))
    assert o["macro.fear_greed"].value == 28 and o["macro.fear_greed"].unit == "index"
    assert o["macro.vix"].value == pytest.approx(25.64)
    assert o["macro.dxy"].value == pytest.approx(102.279)
    assert o["rates.us10y"].value == pytest.approx(4.859) and o["rates.us10y"].unit == "pct"
    assert o["crypto.btc_dominance"].value == pytest.approx(59.35)
    assert o["macro.vix"].observed_at == datetime(2026, 11, 8, 4, 51, 48, 145632, tzinfo=timezone.utc)
    assert all(x.source for x in o.values())


def test_yield_curve():
    o = by_series(from_yield_curve(load("intel_yield_curve")))
    assert o["rates.us3m"].value == pytest.approx(4.0) and o["rates.us30y"].value == pytest.approx(5.26)
    assert o["spread.us3m10y"].value == pytest.approx(0.859)
    assert "spread.us2s10s" not in o          # vino null: no se inventa un valor
    assert o["curve.inverted"].value == 0.0


def test_net_liquidity_uses_its_own_observation_date():
    o = by_series(from_net_liquidity(load("intel_net_liquidity")))
    net = o["liquidity.us_net"]
    assert net.value == pytest.approx(5811.672) and net.unit == "USD bn"
    assert net.observed_at == datetime(2026, 11, 4, tzinfo=timezone.utc)
    assert o["liquidity.fed_assets"].value == pytest.approx(6748.145)


def test_central_bank_rates_keep_their_real_date_and_are_stale():
    obs = from_central_banks(load("intel_central_bank_rates"))
    tur = by_series(obs)["cb.tur.policy_rate"]
    assert tur.value == 45.0 and tur.observed_at.date() == date(2025, 1, 23)
    assert is_stale(tur, NOW)                       # casi dos años: no es un dato actual


def test_market_and_crypto_quotes():
    m = by_series(from_market_quotes(load("intel_market_quotes")))
    assert m["index.gspc"].value == pytest.approx(7376.86) and m["index.gspc"].unit == "USD"
    c = by_series(from_crypto(load("intel_crypto_quotes")))
    assert c["crypto.btc.price"].value == 75769 and c["crypto.btc.market_cap"].unit == "USD"


def test_fresh_quote_is_not_stale():
    assert not is_stale(by_series(from_macro_signals(load("intel_macro_signals")))["macro.vix"], NOW)


def test_news_is_cleaned_deduplicated_and_kept_as_data():
    items = from_news(load("intel_news_feed"))
    assert items and all(isinstance(i, NewsItem) for i in items)
    first = items[0]
    assert first.id and len(first.id) == 40 and first.link.startswith("https://")
    assert "<" not in first.summary and "&amp;" not in first.summary
    assert len({i.id for i in items}) == len(items)
    doubled = from_news({"items": load("intel_news_feed")["items"] * 2})
    assert len(doubled) == len(items)


def test_clean_text_strips_html_and_limits_length():
    assert clean_text("<b>Hola</b> &amp; <i>adiós</i>") == "Hola & adiós"
    assert len(clean_text("x" * 10_000)) <= 2000


@pytest.mark.parametrize("bad", [None, "", "abc", {"signals": "no-es-dict"}, {"signals": {"vix": {"price": "NaN"}}}])
def test_malformed_payloads_give_no_observations_instead_of_crashing(bad):
    assert from_macro_signals(bad) == []


def test_clean_text_removes_a_truncated_tag():
    # caso real: el feed corta el resumen a mitad de una etiqueta
    assert clean_text("Iran Before Israeli Election</span>\n\n   <div...") == "Iran Before Israeli Election"

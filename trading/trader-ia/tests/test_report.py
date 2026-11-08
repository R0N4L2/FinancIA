import math

import pytest

from trader.report import bot_stats, parse_votes, render, shadow_summary


def test_bot_stats():
    closed = [(10.0, 0.01), (-5.0, -0.005), (20.0, 0.02), (-15.0, -0.015)]
    s = bot_stats(closed, open_count=1)
    assert s["closed"] == 4 and s["open"] == 1
    assert s["pnl_usdt"] == pytest.approx(10.0)
    assert s["win_rate_pct"] == pytest.approx(50.0)
    assert s["profit_factor"] == pytest.approx(30 / 20)
    assert s["max_drawdown_usdt"] == pytest.approx(15.0)   # de +25 acumulado a +10


def test_bot_stats_without_trades():
    s = bot_stats([], open_count=0)
    assert s["closed"] == 0 and s["win_rate_pct"] is None and s["profit_factor"] is None


def test_profit_factor_without_losses_is_infinite():
    assert math.isinf(bot_stats([(5.0, 0.005)], 0)["profit_factor"])


def test_parse_votes_from_decision_reason():
    reason = "consenso +0.80 > +0.00 | case_memory=+0.80 committee:airllm=-0.40 financia_predictor=+0.10"
    assert parse_votes(reason) == {"case_memory": 0.8, "committee:airllm": -0.4, "financia_predictor": 0.1}
    assert parse_votes("falta voto obligatorio: case_memory") == {}


def test_shadow_summary_compares_allowed_vs_blocked_outcomes():
    rows = [(True, 0.02), (True, 0.0), (False, -0.01), (False, -0.03), (False, None)]   # None: aún sin 24h
    s = shadow_summary(rows)
    assert s["allowed"] == 2 and s["blocked"] == 3 and s["pending"] == 1
    assert s["allowed_mean_pct"] == pytest.approx(1.0)
    assert s["blocked_mean_pct"] == pytest.approx(-2.0)


def test_render_mentions_both_bots_and_is_markdown():
    data = {"since": "2026-11-08", "until": "2026-11-15", "ab_start": "2026-11-08",
            "bots": {"bot_baseline": bot_stats([], 0), "bot_ai": bot_stats([(5.0, 0.005)], 0)},
            "market": {"BTC/USDT": 1.5, "cesta": -0.5}, "risk": {"var95_1d_hrp": 3.9},
            "shadow": shadow_summary([]), "votes": {}}
    md = render(data)
    assert md.startswith("# Informe semanal") and "bot_baseline" in md and "bot_ai" in md and "|" in md

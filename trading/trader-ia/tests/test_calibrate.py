import pytest

from trader.bench.calibrate import choose_threshold, evaluate, split_by_date

CUT = "2026-01-01"


def row(ts, score, profit):
    return {"signal_ts": ts, "score": score, "profit_ratio": profit}


def test_split_by_date():
    rows = [row("2025-12-31T23:00:00+00:00", 0, 0), row("2026-01-01T00:00:00+00:00", 0, 0)]
    dev, test = split_by_date(rows, CUT)
    assert len(dev) == 1 and len(test) == 1


def test_threshold_is_chosen_only_on_dev_and_needs_enough_trades():
    # en desarrollo, las señales con score alto ganan; hay 25 por encima de -0,2
    dev = [row("2025-01-01", -0.9, -0.02)] * 30 + [row("2025-01-01", -0.1, 0.01)] * 25
    t = choose_threshold(dev, min_trades=20)
    assert -0.9 < t <= -0.1


def test_no_threshold_when_nothing_beats_the_base():
    dev = [row("2025-01-01", s, -0.01) for s in (-0.5, -0.3, -0.1)] * 10
    assert choose_threshold(dev, min_trades=5) is None


def test_evaluate_reports_filtered_vs_base():
    test = [row("2026-02-01", -0.1, 0.02), row("2026-02-01", -0.8, -0.03), row("2026-02-01", -0.05, -0.01)]
    r = evaluate(test, threshold=-0.2)
    assert r["n"] == 3 and r["allowed"] == 2
    assert r["base_mean_pct"] == pytest.approx(-0.6667, abs=1e-3)
    assert r["filtered_mean_pct"] == pytest.approx(0.5)
    assert r["filtered_win_rate_pct"] == pytest.approx(50.0)

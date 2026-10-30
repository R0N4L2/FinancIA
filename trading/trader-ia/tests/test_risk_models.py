import numpy as np
import pandas as pd
import pytest

from trader.risk_models import hrp_weights, log_returns, monte_carlo_var, portfolio_weights


@pytest.fixture
def closes() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    n = 500
    market = rng.normal(0, 0.02, n)
    data = {
        "A": 100 * np.exp(np.cumsum(market + rng.normal(0, 0.005, n))),           # muy ligado al mercado
        "B": 100 * np.exp(np.cumsum(market + rng.normal(0, 0.005, n))),           # casi igual que A
        "C": 100 * np.exp(np.cumsum(rng.normal(0, 0.04, n))),                     # independiente y volátil
    }
    return pd.DataFrame(data, index=pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC"))


def test_weights_sum_to_one_and_respect_bounds(closes):
    for method, w in portfolio_weights(closes, max_weight=0.6).items():
        assert sum(w.values()) == pytest.approx(1, abs=1e-6), method
        assert all(-1e-9 <= v <= 1 + 1e-9 for v in w.values()), method
    assert max(portfolio_weights(closes, max_weight=0.6)["min_variance"].values()) <= 0.6 + 1e-6


def test_hrp_splits_risk_between_clusters(closes):
    w = hrp_weights(closes.pct_change().dropna())
    # A y B forman un grupo: juntos no deberían acaparar todo, y C (volátil) pesa menos que cada uno
    assert w["C"] < w["A"] and w["C"] < w["B"]


def test_monte_carlo_var_is_ordered_and_scales_with_horizon(closes):
    r = log_returns(closes)
    w = {"A": 0.4, "B": 0.4, "C": 0.2}
    one = monte_carlo_var(r, w, horizon_days=1, simulations=5000)
    week = monte_carlo_var(r, w, horizon_days=7, simulations=5000)
    assert 0 < one["var95"] < one["var99"] and one["cvar95"] >= one["var95"]
    assert week["var95"] > one["var95"]

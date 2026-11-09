from datetime import datetime, timedelta, timezone

import pytest

from trader.risk_gate import RiskLimits, check_entry, estimate_slippage, is_fresh, position_stake

SNAPSHOT = {
    "ts": "2026-10-29T00:00:00+00:00",
    "weights": {"hrp": {"BTC/USDT": 0.5, "ETH/USDT": 0.3, "SOL/USDT": 0.2}},
    "mc_var": {"portfolio:hrp:1d": {"var95": 0.03, "var99": 0.06, "cvar95": 0.045}},
}
LIMITS = RiskLimits(max_exposure_pct=0.30, max_daily_loss_pct=0.02, var_budget_1d=0.01,
                    max_slippage_pct=0.005, method="hrp")


# ── tamaño de posición ──

def test_stake_follows_portfolio_weight():
    # 10000 * 30% de exposición máxima * 50% de peso = 1500, pero nunca más de lo propuesto
    assert position_stake("BTC/USDT", 10_000, 1_000, SNAPSHOT, LIMITS) == pytest.approx(1_000)
    assert position_stake("SOL/USDT", 10_000, 1_000, SNAPSHOT, LIMITS) == pytest.approx(600)


def test_stake_shrinks_when_var_exceeds_budget():
    hot = {**SNAPSHOT, "mc_var": {"portfolio:hrp:1d": {"var95": 0.06}}}
    # exposición 30% * VaR 6% = 1,8% > presupuesto 1%  ->  factor 1/1,8
    assert position_stake("SOL/USDT", 10_000, 1_000, hot, LIMITS) == pytest.approx(600 / 1.8)


def test_stake_without_snapshot_keeps_proposed_only_when_allowed():
    # backtest: no hay snapshot de riesgo histórico, se usa el tamaño fijo
    assert position_stake("BTC/USDT", 10_000, 1_000, None, LIMITS, allow_missing=True) == 1_000
    # en vivo/dry-run sin snapshot (o caducado) no se opera
    assert position_stake("BTC/USDT", 10_000, 1_000, None, LIMITS) == 0


@pytest.mark.parametrize("weight", [float("nan"), float("inf"), -0.1, 1.5, "0.3", None])
def test_invalid_weight_gives_zero(weight):
    snap = {**SNAPSHOT, "weights": {"hrp": {"BTC/USDT": weight}}}
    assert position_stake("BTC/USDT", 10_000, 1_000, snap, LIMITS) == 0


@pytest.mark.parametrize("var", [None, 0, -0.01, float("nan"), float("inf")])
def test_invalid_var_gives_zero(var):
    snap = {**SNAPSHOT, "mc_var": {"portfolio:hrp:1d": {"var95": var}}}
    assert position_stake("BTC/USDT", 10_000, 1_000, snap, LIMITS) == 0


def test_missing_var_gives_zero():
    assert position_stake("BTC/USDT", 10_000, 1_000, {**SNAPSHOT, "mc_var": {}}, LIMITS) == 0


def test_unknown_pair_gets_zero():
    assert position_stake("DOGE/USDT", 10_000, 1_000, SNAPSHOT, LIMITS) == 0


def test_snapshot_freshness():
    now = datetime(2026, 10, 29, 12, tzinfo=timezone.utc)
    assert is_fresh(SNAPSHOT, now, max_age_hours=48)
    assert not is_fresh(SNAPSHOT, now + timedelta(days=3), max_age_hours=48)
    assert not is_fresh(None, now, 48)
    assert not is_fresh({"ts": "basura"}, now, 48)


# ── control de entrada ──

def test_entry_ok():
    ok, reason = check_entry(stake=1_000, equity=10_000, open_exposure=1_000, daily_pnl_pct=-0.005,
                             slippage_pct=0.001, limits=LIMITS)
    assert ok, reason


@pytest.mark.parametrize("kwargs, word", [
    ({"open_exposure": 2_500}, "exposición"),
    ({"daily_pnl_pct": -0.025}, "pérdida diaria"),
    ({"slippage_pct": 0.01}, "deslizamiento"),
    ({"stake": 0}, "tamaño"),
    ({"equity": float("nan")}, "inválido"),
    ({"slippage_pct": float("nan")}, "deslizamiento"),
    ({"slippage_pct": float("inf")}, "deslizamiento"),
])
def test_entry_blocked(kwargs, word):
    args = dict(stake=1_000, equity=10_000, open_exposure=0, daily_pnl_pct=0, slippage_pct=0, limits=LIMITS)
    ok, reason = check_entry(**{**args, **kwargs})
    assert not ok and word in reason


def test_unknown_slippage_is_not_blocking():
    # en backtest no hay libro de órdenes: None significa "no medido", no "infinito"
    ok, _ = check_entry(stake=1_000, equity=10_000, open_exposure=0, daily_pnl_pct=0,
                        slippage_pct=None, limits=LIMITS)
    assert ok


# ── deslizamiento ──

def test_slippage_walks_the_book():
    asks = [[100.0, 5.0], [101.0, 5.0], [110.0, 100.0]]
    assert estimate_slippage(asks, 400) == pytest.approx(0)        # cabe en el primer nivel
    # 1000 USDT: 500 a 100 (5 uds) + 500 a 101 (4,95 uds) -> precio medio ≈ 100,4975
    assert estimate_slippage(asks, 1_000) == pytest.approx(1000 / (5 + 500 / 101) / 100 - 1)


def test_slippage_insufficient_depth_is_infinite():
    assert estimate_slippage([[100.0, 1.0]], 1_000) == float("inf")
    assert estimate_slippage([], 10) == float("inf")

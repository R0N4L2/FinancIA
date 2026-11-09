"""Límites de una tesis en código: geometría válida y tamaño acotado por posición y por riesgo."""
import pytest

from thesis.decision.limits import Proposal, enforce_limits

SIG = {"symbol": "BTC/USDT", "price": 100.0, "1h": {"atr14": 1.0}, "stale": False}


def prop(**over):
    base = dict(symbol="BTC/USDT", entry=100.0, stop=96.0, take_profit=110.0, size_pct=0.10, horizon_hours=48,
                confidence=0.6, rationale="r", invalidation="i", evidence_refs=["N1"])
    return Proposal(**{**base, **over})


def test_size_is_capped_by_risk_budget():
    # stop al 12 %: con un 1 % de riesgo máximo, la posición no puede pasar del 8,33 %
    p, notes = enforce_limits(prop(stop=88.0), SIG, max_position_pct=0.10, max_risk_pct=0.01)
    assert p.size_pct == pytest.approx(0.01 / 0.12) and notes
    assert p.size_pct * (p.entry - p.stop) / p.entry <= 0.01 + 1e-12


def test_size_is_capped_by_position_limit():
    p, _ = enforce_limits(prop(stop=99.5, size_pct=0.5), {**SIG, "1h": {"atr14": 0.5}}, 0.10, 0.01)
    assert p.size_pct == pytest.approx(0.10)


def test_valid_small_thesis_passes_unchanged():
    p, notes = enforce_limits(prop(size_pct=0.05), SIG, 0.10, 0.01)
    assert p.size_pct == 0.05 and notes == []


@pytest.mark.parametrize("over, fragment", [
    ({"stop": 101.0}, "stop"),
    ({"take_profit": 99.0}, "objetivo"),
    ({"entry": 103.0, "stop": 99.0, "take_profit": 110.0}, "precio actual"),
    ({"stop": 99.8}, "ATR"),
    ({"stop": 80.0}, "15"),
    ({"entry": float("nan")}, "número"),
    ({"confidence": 1.5}, "confianza"),
    ({"horizon_hours": 0}, "horizonte"),
    ({"evidence_refs": []}, "evidencia"),
    ({"symbol": "ETH/USDT"}, "activo"),
])
def test_invalid_theses_are_rejected(over, fragment):
    p, notes = enforce_limits(prop(**over), SIG, 0.10, 0.01)
    assert p is None and any(fragment in n for n in notes), notes


def test_stale_prices_reject_everything():
    p, notes = enforce_limits(prop(), {**SIG, "stale": True}, 0.10, 0.01)
    assert p is None and any("caducad" in n for n in notes)


def test_risk_never_exceeds_the_cap_by_float_rounding():
    import random
    rnd = random.Random(7)
    for _ in range(20000):
        entry = rnd.uniform(1, 100000)
        stop = entry * (1 - rnd.uniform(0.101, 0.149))
        p, _ = enforce_limits(prop(entry=entry, stop=stop, take_profit=entry * 1.3),
                              {**SIG, "price": entry, "1h": {"atr14": 0}}, 0.10, 0.01)
        assert p.risk_pct <= 0.01


def test_zero_atr_still_requires_a_minimum_stop_distance():
    p, notes = enforce_limits(prop(stop=99.99), {**SIG, "1h": {"atr14": 0}}, 0.10, 0.01)
    assert p is None and any("0.2" in n or "0,2" in n for n in notes)

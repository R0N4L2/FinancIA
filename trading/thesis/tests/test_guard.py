"""Guard: política determinista sobre un borrador, antes de gastar en el revisor."""
from datetime import datetime, timedelta, timezone

import pytest

from thesis.control.guard import Policy, check

NOW = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)


def thesis(**over):
    return {"id": 1, "status": "draft", "symbol": "BTC/USDT", "entry": 100.0, "stop": 96.0, "take_profit": 110.0,
            "size_pct": 0.05, "risk_pct": 0.002, "confidence": 0.6, "expires_at": NOW + timedelta(hours=1), **over}


def ctx(**over):
    return {"now": NOW, "research_status": "sufficient", "exposure": 0.0, "active_symbols": set(),
            "recent_count": 0, "signals": {"price": 100.2, "stale": False}, **over}


def test_good_draft_passes():
    assert check(thesis(), ctx()) == []


@pytest.mark.parametrize("t_over, c_over, fragment", [
    ({"status": "pending_confirmation"}, {}, "borrador"),
    ({"expires_at": NOW - timedelta(minutes=1)}, {}, "caducado"),
    ({}, {"research_status": "insufficient"}, "investigación"),
    ({"confidence": 0.5}, {}, "confianza"),
    ({"take_profit": 104.0}, {}, "beneficio/riesgo"),
    ({}, {"active_symbols": {"BTC/USDT"}}, "ya hay"),
    ({}, {"exposure": 0.28}, "exposición"),
    ({}, {"recent_count": 5}, "24 h"),
    ({}, {"signals": {"price": 102.0, "stale": False}}, "se ha movido"),
    ({}, {"signals": {"price": 100.0, "stale": True}}, "caducad"),
    ({"risk_pct": 0.02}, {}, "riesgo"),
])
def test_policy_violations_are_explained(t_over, c_over, fragment):
    reasons = check(thesis(**t_over), ctx(**c_over))
    assert reasons and any(fragment in r for r in reasons), reasons


def test_negative_expected_value_is_rejected_even_above_thresholds():
    # 0,55 de confianza con beneficio/riesgo 1,5 tiene esperanza positiva; con 0,35 no
    assert check(thesis(confidence=0.55, take_profit=106.0), ctx()) == []
    reasons = check(thesis(confidence=0.35, take_profit=106.0), ctx(), Policy(min_confidence=0.3))
    assert any("esperanza" in r for r in reasons)

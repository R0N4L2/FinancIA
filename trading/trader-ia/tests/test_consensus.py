import math

import pytest

from trader.consensus import Vote, aggregate

W = {"local_filter": 1.0, "committee": 2.0, "predictor": 0.0}  # el predictor vota con peso 0 (DECISIONES.md)


def test_weighted_net_score():
    d = aggregate([Vote("local_filter", 0.5), Vote("committee", 0.2)], W, required={"local_filter"})
    assert d.allow and d.net == pytest.approx((0.5 * 1 + 0.2 * 2) / 3)


def test_negative_net_blocks():
    d = aggregate([Vote("local_filter", 0.3), Vote("committee", -0.4)], W, required={"local_filter"})
    assert not d.allow and d.net < 0


def test_veto_aborts_regardless_of_others():
    d = aggregate([Vote("local_filter", 1.0), Vote("committee", -1.0, reason="hackeo activo")], W,
                  required={"local_filter"})
    assert not d.allow and "veto" in d.reason and "hackeo" in d.reason


def test_missing_required_source_blocks():
    # el filtro local falló o tardó demasiado: no se abre la operación
    d = aggregate([Vote("committee", 0.9)], W, required={"local_filter"})
    assert not d.allow and "local_filter" in d.reason


def test_optional_source_missing_is_ignored():
    d = aggregate([Vote("local_filter", 0.4)], W, required={"local_filter"})
    assert d.allow and d.net == pytest.approx(0.4)


@pytest.mark.parametrize("bad", [math.nan, math.inf, 1.5, -3])
def test_invalid_scores_are_dropped(bad):
    d = aggregate([Vote("local_filter", 0.4), Vote("committee", bad)], W, required={"local_filter"})
    assert d.allow and d.net == pytest.approx(0.4) and "committee" in d.dropped


def test_zero_weight_votes_are_recorded_but_do_not_move_net():
    d = aggregate([Vote("local_filter", 0.2), Vote("predictor", -0.9)], W, required={"local_filter"})
    assert d.allow and d.net == pytest.approx(0.2)


def test_unknown_source_is_dropped():
    d = aggregate([Vote("local_filter", 0.2), Vote("random_bot", -0.9)], W, required={"local_filter"})
    assert d.allow and "random_bot" in d.dropped


def test_claude_committee_score_mapping():
    from trader.committee_claude import score
    assert score("BUY", 0.7) == 0.7 and score("SELL", 0.7) == -0.7 and score("HOLD", 0.9) == 0
    assert score("BUY", 5) == 1.0


def test_zero_weight_source_cannot_veto():
    d = aggregate([Vote("local_filter", 0.3), Vote("predictor", -1.0)], W, required={"local_filter"})
    assert d.allow


def test_no_weighted_votes_blocks_even_with_negative_threshold():
    d = aggregate([Vote("predictor", 0.5)], W, required=set(), min_net=-0.5)
    assert not d.allow


def test_negative_weight_source_is_dropped():
    d = aggregate([Vote("local_filter", 0.3), Vote("evil", -0.9)], {**W, "evil": -2.0}, required={"local_filter"})
    assert d.allow and "evil" in d.dropped

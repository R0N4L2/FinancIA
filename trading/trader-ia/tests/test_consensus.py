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


# ── votos de FinancIA ──

@pytest.mark.parametrize("n, acc, expected", [
    (10, 90.0, 0.0),     # pocas predicciones evaluadas: sin peso
    (30, 50.0, 0.0),     # como lanzar una moneda: sin peso
    (40, 45.0, 0.0),     # peor que una moneda: sin peso (nunca negativo)
    (50, 60.0, 0.2),     # (0,60 - 0,5) * 2
    (80, 75.0, 0.5),
    (100, 100.0, 1.0),
])
def test_accuracy_weight(n, acc, expected):
    from trader.consensus import accuracy_weight
    assert accuracy_weight(n, acc) == pytest.approx(expected)


@pytest.mark.parametrize("bad", [None, math.nan, "70"])
def test_accuracy_weight_invalid_is_zero(bad):
    from trader.consensus import accuracy_weight
    assert accuracy_weight(50, bad) == 0.0


@pytest.mark.parametrize("change_pct, expected", [(5.0, 0.5), (-3.0, -0.3), (25.0, 1.0), (-40.0, -0.999), (0.0, 0.0)])
def test_predictor_vote_scales_expected_change(change_pct, expected):
    from trader.consensus import predictor_vote
    assert predictor_vote(change_pct).score == pytest.approx(expected) and predictor_vote(change_pct).source == "financia_predictor"


def test_predictor_vote_never_vetoes():
    # un -100% esperado no debe convertirse en veto (-1 exacto): el veto es solo para el comité
    from trader.consensus import predictor_vote
    assert predictor_vote(-100.0).score > -1.0


@pytest.mark.parametrize("bad", [None, math.nan, math.inf, "5"])
def test_predictor_vote_invalid_is_none(bad):
    from trader.consensus import predictor_vote
    assert predictor_vote(bad) is None


# ── umbral mínimo por fuente (filtro calibrado) ──

def test_gate_blocks_when_required_vote_is_below_its_threshold():
    w = {"case_memory": 1.0, "committee:airllm": 0.0}
    d = aggregate([Vote("case_memory", 0.5)], w, required={"case_memory"}, gates={"case_memory": 0.63})
    assert not d.allow and "umbral" in d.reason


def test_gate_passes_at_or_above_threshold():
    w = {"case_memory": 1.0}
    assert aggregate([Vote("case_memory", 0.63)], w, required={"case_memory"}, gates={"case_memory": 0.63}).allow


def test_zero_weight_votes_do_not_change_a_gated_decision():
    w = {"case_memory": 1.0, "committee:airllm": 0.0, "committee:claude": 0.0}
    votes = [Vote("case_memory", 0.8), Vote("committee:airllm", -0.9), Vote("committee:claude", -0.5)]
    d = aggregate(votes, w, required={"case_memory"}, gates={"case_memory": 0.63})
    assert d.allow and d.net == pytest.approx(0.8)

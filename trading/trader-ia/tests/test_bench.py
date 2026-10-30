import pytest

from trader.bench.metrics import filter_report, parse_decision


def test_filter_report_measures_value_added():
    # 4 señales: 2 ganadoras (+3%, +1%) y 2 perdedoras (−2%, −2%)
    profits = [0.03, 0.01, -0.02, -0.02]
    allowed = [True, False, False, True]
    r = filter_report(profits, allowed, latencies_ms=[100, 200, 300, 400], peak_ram_mb=900)
    assert r["n"] == 4 and r["allowed"] == 2
    assert r["base_win_rate"] == pytest.approx(0.5)
    assert r["filtered_win_rate"] == pytest.approx(0.5)
    assert r["base_profit_sum"] == pytest.approx(0.0)
    assert r["filtered_profit_sum"] == pytest.approx(0.01)
    assert r["latency_p50_ms"] == pytest.approx(250)
    assert r["peak_ram_mb"] == 900


def test_failures_count_as_blocked():
    # un fallo o timeout (None) = no se opera
    r = filter_report([0.05, -0.01], [None, True], latencies_ms=[None, 50], peak_ram_mb=100)
    assert r["allowed"] == 1 and r["failures"] == 1
    assert r["filtered_profit_sum"] == pytest.approx(-0.01)


@pytest.mark.parametrize("text, expected", [
    ('{"allow": true, "confidence": 0.7}', (True, 0.7)),
    ('blah {"allow": false, "confidence": 0.9} fin', (False, 0.9)),
    ("<think>hmm</think>\n{\"allow\": true, \"confidence\": 2}", (True, 1.0)),
    ("no lo sé", None),
    ('{"allow": "quizá"}', None),
    ('{"allow": true}', None),                        # sin confianza: no es un voto válido
    ('{"allow": true, "confidence": "alta"}', None),
    ('{"allow": true, "confidence": NaN}', None),
])
def test_parse_decision(text, expected):
    assert parse_decision(text) == expected


@pytest.mark.parametrize("p_true, expected", [
    (0.9, '{"allow": true, "confidence": 0.8}'),
    (0.2, '{"allow": false, "confidence": 0.6}'),
    (0.5, '{"allow": false, "confidence": 0.0}'),   # empate: no se opera
])
def test_noul_probability_to_decision(p_true, expected):
    from trader.bench.run import noul_to_decision
    assert parse_decision(noul_to_decision(p_true)) == parse_decision(expected)


@pytest.mark.parametrize("bad", [None, float("nan"), 1.5, -0.1, "0.7"])
def test_invalid_noul_gives_no_decision(bad):
    from trader.bench.run import noul_to_decision
    assert parse_decision(noul_to_decision(bad)) is None


def test_vote_to_decision_text():
    from trader.bench.run import vote_to_decision
    from trader.consensus import Vote
    assert parse_decision(vote_to_decision(Vote("case_memory", 0.4))) == (True, 0.4)
    assert parse_decision(vote_to_decision(Vote("case_memory", -0.7))) == (False, 0.7)
    assert parse_decision(vote_to_decision(None)) is None

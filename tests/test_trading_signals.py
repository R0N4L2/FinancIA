import pytest

from data.trading_signals import sentiment_vote


@pytest.mark.parametrize("analysis, expected", [
    ({"signal": "COMPRAR", "confidence": 70}, ("BUY", 0.7)),
    ({"signal": "VENDER", "confidence": 40}, ("SELL", -0.4)),
    ({"signal": "MANTENER", "confidence": 90}, ("HOLD", 0.0)),
    ({"signal": "COMPRAR", "confidence": 250}, ("BUY", 1.0)),
])
def test_sentiment_vote(analysis, expected):
    action, vote = sentiment_vote(analysis)
    assert action == expected[0] and vote == pytest.approx(expected[1])


@pytest.mark.parametrize("analysis", [
    {"signal": "MANTENER", "confidence": 0, "error": "No se pudo parsear JSON"},  # fallo de Claude: no es un voto
    {"signal": "COMPRAR"},
    {"signal": "COMPRAR", "confidence": "alta"},
    {"signal": "QUIZÁS", "confidence": 50},
    {},
])
def test_invalid_analysis_gives_no_vote(analysis):
    assert sentiment_vote(analysis) is None

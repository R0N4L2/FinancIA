import math

import numpy as np
import pandas as pd
import pytest

from trader.memory.cases import FEATURES, HORIZON_H, build_frame, memory_vote, nearest_outcomes, standardize
from trader.db import connect


# ── voto a partir de los casos parecidos ──

@pytest.mark.parametrize("mean_ret, n, expected", [
    (0.01, 50, 1.0),       # +1% medio en 24h -> voto máximo
    (0.005, 50, 0.5),
    (-0.004, 50, -0.4),
    (-0.05, 50, -0.999),   # nunca veta
    (0.02, 5, None),       # pocos casos: sin voto
])
def test_memory_vote(mean_ret, n, expected):
    v = memory_vote(mean_ret, n)
    if expected is None:
        assert v is None
    else:
        assert v.source == "case_memory" and v.score == pytest.approx(expected)


@pytest.mark.parametrize("bad", [None, math.nan, math.inf])
def test_memory_vote_invalid(bad):
    assert memory_vote(bad, 50) is None


# ── construcción de casos ──

def _candles(n=400, seed=0):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    idx = pd.date_range("2025-01-01", periods=n, freq="h", tz="UTC")
    return pd.DataFrame({"open": close, "high": close * 1.005, "low": close * 0.995, "close": close,
                         "volume": rng.uniform(1, 2, n)}, index=idx)


def test_forward_return_is_the_next_24h():
    pair, btc = _candles(seed=1), _candles(seed=2)
    frame = build_frame(pair, btc)
    t = frame.index[10]
    expected = pair["close"].shift(-HORIZON_H).loc[t] / pair["close"].loc[t] - 1
    assert frame.loc[t, "fwd_ret"] == pytest.approx(expected)
    assert list(frame.columns[:len(FEATURES)]) == FEATURES
    assert frame[FEATURES].notna().all().all()          # sin huecos en las variables
    assert frame["fwd_ret"].iloc[-HORIZON_H:].isna().all()   # las últimas 24h aún no tienen resultado


def test_standardize_uses_given_stats():
    df = pd.DataFrame({"a": [1.0, 2.0, 3.0], "b": [10.0, 10.0, 10.0]})
    out = standardize(df, mean=pd.Series({"a": 2.0, "b": 10.0}), std=pd.Series({"a": 1.0, "b": 0.0}))
    assert out["a"].tolist() == [-1.0, 0.0, 1.0]
    assert out["b"].tolist() == [0.0, 0.0, 0.0]          # desviación 0 no divide por cero


# ── consulta sin mirar al futuro (contra PostgreSQL con pgvector) ──

@pytest.fixture
def conn():
    c = connect()
    if c is None:
        pytest.skip("PostgreSQL no disponible")
    with c.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        if cur.fetchone() is None:
            pytest.skip("pgvector no instalado")
    yield c
    c.rollback()
    c.close()


def test_nearest_only_uses_cases_with_known_outcome(conn):
    with conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE cases (symbol text, ts timestamptz, emb vector(2), fwd_ret float8)")
        cur.executemany("INSERT INTO cases VALUES ('X', %s, %s, %s)", [
            ("2026-01-01 00:00+00", "[0,0]", 0.01),
            ("2026-01-01 01:00+00", "[0,0.1]", 0.03),
            ("2026-01-02 00:00+00", "[0,0]", -0.50),   # su resultado se conoce después de la señal
        ])
    signal_ts = pd.Timestamp("2026-01-02 12:00", tz="UTC")
    mean, n = nearest_outcomes(conn, "X", signal_ts, [0.0, 0.0], k=10, table="cases")
    assert n == 2 and mean == pytest.approx(0.02)    # el caso de 24h antes de la señal queda fuera

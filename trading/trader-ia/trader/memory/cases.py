"""Memoria de casos parecidos (RAG sobre la propia historia, con pgvector).

Cada vela de 1h es un caso: su vector son las 10 variables que ve el filtro de IA (7 del par + 3 de BTC),
estandarizadas, y su resultado es el rendimiento de las 24h siguientes. Ante una señal se buscan los k casos
más parecidos del mismo par **cuyo resultado ya se conocía** en ese momento (ts + 24h <= señal), así el voto
no mira al futuro ni en backtest. El voto es un voto más del consenso, con peso 0 hasta medir su acierto.

Uso: uv run python -m trader.memory.cases build      # reconstruye memory.cases desde market.ohlcv
"""
import io
import json
import math
import re
import sys
from datetime import timedelta

import pandas as pd

from ..bench.dataset import features
from ..consensus import Vote
from ..db import connect, load_closes
from ..jobs import SYMBOLS

HORIZON_H = 24
K = 50
MIN_CASES = 20
PAIR_FEATURES = ["rsi14", "adx14", "atr_pct", "dist_ema200_pct", "change_24h_pct", "change_7d_pct", "rel_volume_24h"]
BTC_FEATURES = ["dist_ema200_pct", "change_24h_pct", "change_7d_pct"]
FEATURES = PAIR_FEATURES + [f"btc_{c}" for c in BTC_FEATURES]
_TABLE = re.compile(r"^[a-z_]+(\.[a-z_]+)?$")


def build_frame(pair: pd.DataFrame, btc: pd.DataFrame) -> pd.DataFrame:
    """Variables por vela + rendimiento de las 24h siguientes (NaN mientras no se conoce)."""
    f = features(pair["close"], pair["high"], pair["low"], pair["volume"])[PAIR_FEATURES]
    b = features(btc["close"], btc["high"], btc["low"], btc["volume"])[BTC_FEATURES].add_prefix("btc_")
    frame = f.join(b, how="inner").dropna()
    frame["fwd_ret"] = (pair["close"].shift(-HORIZON_H) / pair["close"] - 1).reindex(frame.index)
    return frame


def standardize(df: pd.DataFrame, mean: pd.Series, std: pd.Series) -> pd.DataFrame:
    return (df - mean) / std.replace(0, 1)


def memory_vote(mean_ret, n: int) -> Vote | None:
    """Rendimiento medio a 24h de los casos parecidos -> voto: ±1% = ±1, acotado a (-1, 1] para no vetar."""
    if n < MIN_CASES or not isinstance(mean_ret, (int, float)) or not math.isfinite(mean_ret):
        return None
    return Vote("case_memory", max(-0.999, min(1.0, mean_ret / 0.01)),
                f"{n} casos parecidos: {mean_ret:+.2%} medio a 24h")


def nearest_outcomes(conn, symbol: str, signal_ts: pd.Timestamp, emb: list[float], k: int = K,
                     table: str = "memory.cases") -> tuple[float | None, int]:
    if not _TABLE.match(table):
        raise ValueError(f"tabla no válida: {table}")
    known_before = signal_ts - timedelta(hours=HORIZON_H)
    with conn.cursor() as cur:
        cur.execute(f"SELECT avg(fwd_ret), count(*) FROM (SELECT fwd_ret FROM {table} "
                    f"WHERE symbol = %s AND ts <= %s AND fwd_ret IS NOT NULL "
                    f"ORDER BY emb <-> %s::vector LIMIT %s) s",
                    (symbol, known_before, _vec(emb), k))
        mean, n = cur.fetchone()
    return (float(mean) if mean is not None else None), int(n)


def _vec(values) -> str:
    return "[" + ",".join(f"{float(x):.6g}" for x in values) + "]"


def load_scaler(conn) -> tuple[pd.Series, pd.Series] | None:
    with conn.cursor() as cur:
        cur.execute("SELECT mean, std FROM memory.scaler ORDER BY ts DESC LIMIT 1")
        row = cur.fetchone()
    return (pd.Series(row[0]), pd.Series(row[1])) if row else None


def signal_vector(signal: dict, mean: pd.Series, std: pd.Series) -> list[float]:
    """La señal del filtro ({features, btc}) en el mismo espacio estandarizado que los casos."""
    raw = {**{c: signal["features"][c] for c in PAIR_FEATURES},
           **{f"btc_{c}": signal["btc"][c] for c in BTC_FEATURES}}
    return standardize(pd.DataFrame([raw])[FEATURES], mean[FEATURES], std[FEATURES]).iloc[0].tolist()


def case_vote(conn, signal: dict, signal_ts: pd.Timestamp) -> Vote | None:
    scaler = load_scaler(conn)
    if scaler is None:
        return None
    mean_ret, n = nearest_outcomes(conn, signal["pair"], signal_ts, signal_vector(signal, *scaler))
    return memory_vote(mean_ret, n)


def build(conn) -> int:
    """Reconstruye memory.cases desde las velas de 1h. Estandariza con media y desviación de todas las velas
    (solo distribución de variables, sin usar resultados)."""
    ohlc = {f: load_closes(SYMBOLS, "1h", conn, field=f) for f in ("close", "high", "low", "volume")}
    frames = {s: build_frame(pd.DataFrame({f: ohlc[f][s] for f in ohlc}).dropna(),
                             pd.DataFrame({f: ohlc[f]["BTC/USDT"] for f in ohlc}).dropna()) for s in SYMBOLS}
    allf = pd.concat(frames.values())
    mean, std = allf[FEATURES].mean(), allf[FEATURES].std()
    buf = io.StringIO()
    for sym, fr in frames.items():
        z = standardize(fr[FEATURES], mean, std)
        for ts, row, ret in zip(fr.index, z.itertuples(index=False), fr["fwd_ret"]):
            buf.write(f"{sym}\t{ts.isoformat()}\t{_vec(row)}\t{'' if pd.isna(ret) else ret}\n")
    buf.seek(0)
    with conn.cursor() as cur:
        cur.execute("TRUNCATE memory.cases")
        with cur.copy("COPY memory.cases (symbol, ts, emb, fwd_ret) FROM STDIN WITH (NULL '')") as copy:
            copy.write(buf.read())
        cur.execute("INSERT INTO memory.scaler (mean, std) VALUES (%s, %s)",
                    (json.dumps(mean.to_dict()), json.dumps(std.to_dict())))
    conn.commit()
    return len(allf)


if __name__ == "__main__":
    if sys.argv[1:] != ["build"]:
        sys.exit(__doc__)
    c = connect()
    if c is None:
        sys.exit("PostgreSQL no disponible")
    print(f"{build(c)} casos en memory.cases")
    c.close()

"""Señales etiquetadas para el benchmark: cada compra de la estrategia base con su resultado real.

Las variables se calculan con las velas de 1h hasta la vela de la señal (la anterior a la entrada),
así el modelo ve lo mismo que habría visto en vivo.

Uso: uv run python -m trader.bench.dataset user_data/backtest_results/<export>.zip
"""
import json
import sys
import zipfile
from pathlib import Path

import pandas as pd
import talib

from ..db import ROOT, connect, load_closes

OUT = ROOT / "user_data" / "bench" / "signals.jsonl"


def load_trades(zip_path: Path) -> list[dict]:
    with zipfile.ZipFile(zip_path) as z:
        name = next(n for n in z.namelist() if n.endswith(".json") and "_config" not in n)
        data = json.loads(z.read(name))
    return [t for strat in data["strategy"].values() for t in strat["trades"]]


def features(closes: pd.Series, highs: pd.Series, lows: pd.Series, volume: pd.Series) -> pd.DataFrame:
    c, h, l, v = (s.to_numpy(dtype=float) for s in (closes, highs, lows, volume))
    ema200 = talib.EMA(c, 200)
    return pd.DataFrame({
        "rsi14": talib.RSI(c, 14),
        "adx14": talib.ADX(h, l, c, 14),
        "atr_pct": talib.ATR(h, l, c, 14) / c * 100,
        "dist_ema200_pct": (c / ema200 - 1) * 100,
        "change_24h_pct": (c / pd.Series(c).shift(24).to_numpy() - 1) * 100,
        "change_7d_pct": (c / pd.Series(c).shift(168).to_numpy() - 1) * 100,
        "rel_volume_24h": v / pd.Series(v).rolling(24).mean().to_numpy(),
    }, index=closes.index).round(3)


def build(zip_path: Path) -> list[dict]:
    trades = load_trades(zip_path)
    symbols = sorted({t["pair"] for t in trades} | {"BTC/USDT"})
    conn = connect()
    ohlc = {f: load_closes(symbols, "1h", conn, field=f) for f in ("close", "high", "low", "volume")}
    feats = {s: features(ohlc["close"][s], ohlc["high"][s], ohlc["low"][s], ohlc["volume"][s]) for s in symbols}
    rows = []
    for t in trades:
        signal_ts = pd.Timestamp(t["open_date"]) - pd.Timedelta(hours=1)
        f, btc = feats[t["pair"]], feats["BTC/USDT"]
        if signal_ts not in f.index or f.loc[signal_ts].isna().any():
            continue
        rows.append({"pair": t["pair"], "signal_ts": signal_ts.isoformat(), "profit_ratio": t["profit_ratio"],
                     "features": f.loc[signal_ts].to_dict(),
                     "btc": btc.loc[signal_ts, ["dist_ema200_pct", "change_24h_pct", "change_7d_pct"]].to_dict()})
    return rows


if __name__ == "__main__":
    rows = build(Path(sys.argv[1]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    print(f"{len(rows)} señales -> {OUT}")

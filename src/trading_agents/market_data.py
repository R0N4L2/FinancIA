"""Datos de mercado e indicadores técnicos (calculados en código, no por el modelo)."""
import math

import ta
import yfinance as yf


def _r(x: float, nd: int = 2) -> float | None:
    return None if x is None or math.isnan(x) else round(float(x), nd)


def get_snapshot(symbol: str, period: str = "1y") -> dict:
    df = yf.Ticker(symbol).history(period=period, interval="1d", auto_adjust=True)
    if df.empty or len(df) < 60:
        raise ValueError(f"No hay suficientes datos para {symbol}")

    close, high, low, volume = df["Close"], df["High"], df["Low"], df["Volume"]
    last = close.iloc[-1]

    return {
        "symbol": symbol,
        "date": str(df.index[-1].date()),
        "last_close": _r(last),
        "return_5d_pct": _r((last / close.iloc[-6] - 1) * 100),
        "return_20d_pct": _r((last / close.iloc[-21] - 1) * 100),
        "sma_20": _r(close.rolling(20).mean().iloc[-1]),
        "sma_50": _r(close.rolling(50).mean().iloc[-1]),
        "rsi_14": _r(ta.momentum.RSIIndicator(close, 14).rsi().iloc[-1]),
        "macd_hist": _r(ta.trend.MACD(close).macd_diff().iloc[-1], 3),
        "bollinger_pct_b": _r(ta.volatility.BollingerBands(close).bollinger_pband().iloc[-1]),
        "atr_14_pct": _r(ta.volatility.AverageTrueRange(high, low, close, 14).average_true_range().iloc[-1] / last * 100),
        "volume_vs_20d_avg": _r(volume.iloc[-1] / volume.rolling(20).mean().iloc[-1]),
        "last_10_closes": [_r(c) for c in close.iloc[-10:]],
    }

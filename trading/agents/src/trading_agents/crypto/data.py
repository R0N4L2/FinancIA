"""Datos de mercado cripto (ccxt, públicos, sin claves) e indicadores calculados en código."""
import math

import ccxt
import httpx
import pandas as pd
import ta


def _r(x, nd: int = 2):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), nd)


def _ohlcv(exchange, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
    rows = exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df


def make_exchange(exchange_id: str):
    return getattr(ccxt, exchange_id)({"enableRateLimit": True, "timeout": 20000})


def get_snapshot(exchange, symbol: str, timeframe: str = "4h") -> dict:
    df = _ohlcv(exchange, symbol, timeframe, 300)
    daily = _ohlcv(exchange, symbol, "1d", 120)
    if len(df) < 100 or len(daily) < 60:
        raise ValueError(f"No hay suficientes velas para {symbol}")

    c, h, l, v = df["close"], df["high"], df["low"], df["volume"]
    last = c.iloc[-1]
    atr = ta.volatility.AverageTrueRange(h, l, c, 14).average_true_range().iloc[-1]
    dc = daily["close"]

    return {
        "symbol": symbol,
        "time": df["ts"].iloc[-1].isoformat(),
        "price": _r(last, 6),
        "atr": _r(atr, 6),
        "atr_pct": _r(atr / last * 100),
        "change_24h_pct": _r((last / c.iloc[-7] - 1) * 100),
        "change_7d_pct": _r((last / c.iloc[-43] - 1) * 100),
        "change_30d_pct": _r((dc.iloc[-1] / dc.iloc[-31] - 1) * 100),
        f"ema20_{timeframe}": _r(ta.trend.EMAIndicator(c, 20).ema_indicator().iloc[-1], 6),
        f"ema50_{timeframe}": _r(ta.trend.EMAIndicator(c, 50).ema_indicator().iloc[-1], 6),
        "sma50_1d": _r(dc.rolling(50).mean().iloc[-1], 6),
        "rsi14": _r(ta.momentum.RSIIndicator(c, 14).rsi().iloc[-1]),
        "macd_hist": _r(ta.trend.MACD(c).macd_diff().iloc[-1], 6),
        "bollinger_pct_b": _r(ta.volatility.BollingerBands(c).bollinger_pband().iloc[-1]),
        "adx14": _r(ta.trend.ADXIndicator(h, l, c, 14).adx().iloc[-1]),
        "volume_vs_avg20": _r(v.iloc[-1] / v.rolling(20).mean().iloc[-1]),
        "high_30d": _r(daily["high"].iloc[-30:].max(), 6),
        "low_30d": _r(daily["low"].iloc[-30:].min(), 6),
        "last_12_closes": [_r(x, 6) for x in c.iloc[-12:]],
    }


def get_market_context(symbols: list[str]) -> dict:
    """Contexto de mercado opcional: si una fuente falla, se omite."""
    ctx: dict = {}
    try:
        fng = httpx.get("https://api.alternative.me/fng/?limit=7", timeout=15).json()["data"]
        ctx["fear_greed_index"] = {"today": f"{fng[0]['value']} ({fng[0]['value_classification']})",
                                   "last_7_days": [int(d["value"]) for d in fng]}
    except Exception:
        pass
    try:
        perp = ccxt.binanceusdm({"timeout": 15000})
        ctx["funding_rates_pct"] = {
            s: _r(perp.fetch_funding_rate(f"{s}:{s.split('/')[1]}")["fundingRate"] * 100, 4) for s in symbols}
    except Exception:
        pass
    return ctx

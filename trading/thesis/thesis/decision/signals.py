"""Señales técnicas calculadas en código sobre velas cerradas de market.ohlcv: el modelo las lee, no las calcula."""
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from statistics import fmean

TIMEFRAMES = {"1h": (timedelta(hours=1), 250), "4h": (timedelta(hours=4), 250), "1d": (timedelta(days=1), 300)}
_IDENT = re.compile(r"[a-z_][a-z0-9_]*")


def sma(values: list[float], n: int) -> float | None:
    return fmean(values[-n:]) if len(values) >= n else None


def rsi(closes: list[float], n: int = 14) -> float | None:
    """RSI de Wilder."""
    if len(closes) <= n:
        return None
    deltas = [b - a for a, b in zip(closes, closes[1:])]
    gain = fmean(max(d, 0) for d in deltas[:n])
    loss = fmean(max(-d, 0) for d in deltas[:n])
    for d in deltas[n:]:
        gain = (gain * (n - 1) + max(d, 0)) / n
        loss = (loss * (n - 1) + max(-d, 0)) / n
    if loss == 0:
        return 100.0 if gain > 0 else 50.0
    return 100 - 100 / (1 + gain / loss)


def atr(rows: list[tuple], n: int = 14) -> float | None:
    """ATR de Wilder sobre filas (open, high, low, close)."""
    if len(rows) <= n:
        return None
    trs = [max(h - lo, abs(h - prev[3]), abs(lo - prev[3])) for prev, (_, h, lo, _) in zip(rows, rows[1:])]
    value = fmean(trs[:n])
    for tr in trs[n:]:
        value = (value * (n - 1) + tr) / n
    return value


def _round(x):
    return None if x is None else round(x, 6)


def _frame(rows: list[tuple]) -> dict:
    closes = [r[3] for r in rows]
    return {"close": closes[-1], "sma20": _round(sma(closes, 20)), "sma50": _round(sma(closes, 50)),
            "sma200": _round(sma(closes, 200)), "rsi14": _round(rsi(closes)), "atr14": _round(atr(rows)),
            "high20": max(r[1] for r in rows[-20:]), "low20": min(r[2] for r in rows[-20:]),
            "change_24_bars": _round(closes[-1] / closes[-25] - 1) if len(closes) > 24 else None}


def _trend(f: dict) -> str:
    c, s50, s200 = f["close"], f["sma50"], f["sma200"]
    if s50 is None or s200 is None:
        return "desconocida"
    return "alcista" if c > s50 > s200 else "bajista" if c < s50 < s200 else "lateral"


def binance_symbol(symbol: str) -> str:
    return symbol.replace("/", "")


def live_price(symbol: str, timeout: float = 5) -> float | None:
    """Último precio en Binance (API pública, solo lectura). None si no responde: el llamador lo trata como caducado."""
    import httpx
    try:
        r = httpx.get("https://api.binance.com/api/v3/ticker/price", params={"symbol": binance_symbol(symbol)},
                      timeout=timeout)
        r.raise_for_status()
        price = float(r.json()["price"])
        return price if price > 0 else None
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return None


def technical_snapshot(conn, symbol: str, now: datetime | None = None, schema: str = "market") -> dict:
    if not _IDENT.fullmatch(schema):
        raise ValueError(f"esquema no válido: {schema}")
    now = now or datetime.now(timezone.utc)
    out = {"symbol": symbol}
    last_1h = None
    with conn.cursor() as cur:
        for tf, (step, bars) in TIMEFRAMES.items():
            cur.execute(f"SELECT ts, open, high, low, close FROM {schema}.ohlcv WHERE symbol = %s AND timeframe = %s "
                        "AND ts <= %s ORDER BY ts DESC LIMIT %s", (symbol, tf, now - step, bars))
            rows = cur.fetchall()[::-1]
            if len(rows) < 30:
                if tf == "1h":
                    raise LookupError(f"no hay velas suficientes de {symbol}")
                continue
            if tf == "1h":
                last_1h = rows[-1][0]
            # caducada si falta más de una vela cerrada (+1 h de margen para la descarga)
            out[tf] = {**_frame([r[1:] for r in rows]),
                       "stale": now - (rows[-1][0] + step) > step + timedelta(hours=1)}
    out["price"] = out["1h"]["close"]
    out["price_at"] = last_1h.astimezone(timezone.utc).isoformat()
    # el precio de referencia es el cierre de la última vela de 1h: más de ~1 h de retraso ya no es "actual"
    out["stale"] = now - (last_1h + timedelta(hours=1)) > timedelta(hours=1, minutes=15)
    out["trend_1d"] = _trend(out["1d"]) if "1d" in out and not out["1d"]["stale"] else "desconocida"
    return out


def fresh_signals(conn, symbol: str, now: datetime | None = None, schema: str = "market",
                  price_fn: Callable[[str], float | None] = live_price) -> dict:
    """Señales de velas cerradas + precio en vivo para comprobar la entrada. Sin precio en vivo: caducado (no se
    aprueba ni se propone nada sobre un precio que puede tener horas)."""
    snap = technical_snapshot(conn, symbol, now=now, schema=schema)
    price = price_fn(symbol)
    if price is None:
        return {**snap, "stale": True, "price_source": "sin precio en vivo", "candle_close": snap["price"]}
    return {**snap, "price": price, "price_source": "binance ticker", "candle_close": snap["price"]}

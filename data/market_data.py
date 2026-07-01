import ccxt
import pandas as pd
import yfinance as yf
from datetime import datetime
from config_loader import CONN, get_default_exchange

_DEFAULT = get_default_exchange(CONN)


def get_exchange(name: str = None) -> ccxt.Exchange:
    name = name or _DEFAULT
    ex_cfg = CONN["exchanges"].get(name, {})
    exchange_class = getattr(ccxt, name)
    params = {}
    if ex_cfg.get("apiKey"):
        params["apiKey"] = ex_cfg["apiKey"]
        params["secret"] = ex_cfg["secret"]
    if ex_cfg.get("passphrase"):
        params["password"] = ex_cfg["passphrase"]
    return exchange_class(params)


def fetch_ohlcv(symbol: str, timeframe: str = "1d", limit: int = 365, exchange_name: str = None) -> pd.DataFrame:
    exchange = get_exchange(exchange_name)
    ohlcv = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
    df = pd.DataFrame(ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df.set_index("timestamp", inplace=True)
    return df


def fetch_ticker(symbol: str, exchange_name: str = None) -> dict:
    exchange = get_exchange(exchange_name)
    ticker = exchange.fetch_ticker(symbol)
    return {
        "symbol": ticker["symbol"],
        "price": ticker["last"],
        "change_24h": ticker["percentage"],
        "high_24h": ticker["high"],
        "low_24h": ticker["low"],
        "volume_24h": ticker["quoteVolume"],
        "bid": ticker["bid"],
        "ask": ticker["ask"],
        "timestamp": datetime.utcnow().isoformat(),
    }


def fetch_orderbook(symbol: str, exchange_name: str = None, depth: int = 10) -> dict:
    exchange = get_exchange(exchange_name)
    ob = exchange.fetch_order_book(symbol, limit=depth)
    return {
        "symbol": symbol,
        "bids": ob["bids"][:depth],
        "asks": ob["asks"][:depth],
        "timestamp": datetime.utcnow().isoformat(),
    }


def fetch_stock(ticker_symbol: str, period: str = "1y") -> pd.DataFrame:
    """Datos de acciones tradicionales vía Yahoo Finance."""
    stock = yf.Ticker(ticker_symbol)
    df = stock.history(period=period)
    return df


def list_markets(exchange_name: str = None) -> list[str]:
    exchange = get_exchange(exchange_name)
    markets = exchange.load_markets()
    return [s for s in markets if "/USDT" in s][:50]


def fetch_balance(exchange_name: str = None) -> dict:
    """Requiere API keys configuradas."""
    exchange = get_exchange(exchange_name)
    balance = exchange.fetch_balance()
    return {k: v for k, v in balance["total"].items() if v and v > 0}

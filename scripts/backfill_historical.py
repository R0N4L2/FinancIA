#!/usr/bin/env python3
"""Backfill de histórico de precios (hasta 10 años) a la base local SQLite.

Re-ejecutable: usa upsert (ON CONFLICT) así que correrlo varias veces no
duplica filas, solo actualiza/completa lo que falte.

Acciones: una llamada por ticker (yfinance period="10y").
Crypto: paginado vía CCXT fetch_ohlcv(since=...) porque los exchanges no
devuelven 10 años en una sola llamada. La cobertura real depende de cuánta
historia tenga el exchange para cada par (no todos existen hace 10 años).
"""

import sys
import os
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import yfinance as yf

from config_loader import CONN, get_watchlist, get_default_exchange
from data.market_data import get_exchange
from data.historical_db import upsert_ohlcv, coverage_report

YEARS = 10
TIMEFRAME = "1d"
TIMEFRAME_MS = 24 * 60 * 60 * 1000
MAX_CANDLES_PER_CALL = 1000


def backfill_stocks() -> None:
    tickers = CONN.get("stocks_watchlist", [])
    print(f"\n--- Acciones ({len(tickers)} símbolos, period=10y) ---")
    for ticker in tickers:
        try:
            df = yf.Ticker(ticker).history(period=f"{YEARS}y")
            n = upsert_ohlcv(df, "stock", ticker, TIMEFRAME, "yfinance")
            print(f"  {ticker}: {n} velas escritas/actualizadas")
        except Exception as e:
            print(f"  {ticker}: ERROR — {e}")


def backfill_crypto(exchange_name: str = None) -> None:
    exchange_name = exchange_name or get_default_exchange(CONN)
    symbols = get_watchlist(CONN)
    print(f"\n--- Crypto ({len(symbols)} símbolos, exchange={exchange_name}, hasta {YEARS} años) ---")

    exchange = get_exchange(exchange_name)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = now_ms - YEARS * 365 * 24 * 60 * 60 * 1000

    for symbol in symbols:
        try:
            since = start_ms
            total = 0
            while since < now_ms:
                batch = exchange.fetch_ohlcv(symbol, timeframe=TIMEFRAME, since=since, limit=MAX_CANDLES_PER_CALL)
                if not batch:
                    break
                df = pd.DataFrame(batch, columns=["timestamp", "open", "high", "low", "close", "volume"])
                total += upsert_ohlcv(df, "crypto", symbol, TIMEFRAME, exchange_name)

                last_ts = batch[-1][0]
                if last_ts < since:
                    break
                since = last_ts + TIMEFRAME_MS

                if len(batch) < MAX_CANDLES_PER_CALL:
                    break
                time.sleep((exchange.rateLimit or 200) / 1000)

            print(f"  {symbol}: {total} velas escritas/actualizadas")
        except Exception as e:
            print(f"  {symbol}: ERROR — {e}")


def print_coverage() -> None:
    print("\n--- Cobertura real lograda ---")
    df = coverage_report()
    if df.empty:
        print("  (sin datos)")
        return
    cols = ["asset_class", "symbol", "source", "rows", "oldest_date", "newest_date", "years_covered"]
    print(df[cols].to_string(index=False))


if __name__ == "__main__":
    backfill_stocks()
    backfill_crypto()
    print_coverage()

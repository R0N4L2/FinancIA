#!/usr/bin/env python3
"""Backfill de histórico de precios (hasta 10 años) a la base local SQLite.

Re-ejecutable e incremental: la primera corrida trae hasta 10 años; las
siguientes solo piden desde la última vela ya guardada (get_last_ts), así
que correrlo a diario es rápido. El upsert (ON CONFLICT) además garantiza
que nunca se duplican filas aunque se solape el rango pedido.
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
from data.historical_db import upsert_ohlcv, coverage_report, get_last_ts
from utils.logging_config import setup_logging

YEARS = 10
TIMEFRAME = "1d"
TIMEFRAME_MS = 24 * 60 * 60 * 1000
MAX_CANDLES_PER_CALL = 1000

logger = setup_logging("backfill")


def backfill_stocks() -> None:
    tickers = CONN.get("stocks_watchlist", [])
    logger.info(f"--- Acciones ({len(tickers)} símbolos) ---")
    for ticker in tickers:
        try:
            last_ts = get_last_ts("stock", ticker, TIMEFRAME)
            if last_ts is None:
                df = yf.Ticker(ticker).history(period=f"{YEARS}y")
            else:
                start_date = (pd.Timestamp(last_ts, unit="ms", tz="UTC") + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
                df = yf.Ticker(ticker).history(start=start_date)

            n = upsert_ohlcv(df, "stock", ticker, TIMEFRAME, "yfinance")
            logger.info(f"  {ticker}: {n} velas escritas/actualizadas")
        except Exception:
            logger.exception(f"  {ticker}: ERROR en backfill")


def backfill_crypto(exchange_name: str = None) -> None:
    exchange_name = exchange_name or get_default_exchange(CONN)
    symbols = get_watchlist(CONN)
    logger.info(f"--- Crypto ({len(symbols)} símbolos, exchange={exchange_name}) ---")

    exchange = get_exchange(exchange_name)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    for symbol in symbols:
        try:
            last_ts = get_last_ts("crypto", symbol, TIMEFRAME)
            since = (last_ts + TIMEFRAME_MS) if last_ts is not None else (now_ms - YEARS * 365 * 24 * 60 * 60 * 1000)
            total = 0

            while since < now_ms:
                batch = exchange.fetch_ohlcv(symbol, timeframe=TIMEFRAME, since=since, limit=MAX_CANDLES_PER_CALL)
                if not batch:
                    break
                df = pd.DataFrame(batch, columns=["timestamp", "open", "high", "low", "close", "volume"])
                total += upsert_ohlcv(df, "crypto", symbol, TIMEFRAME, exchange_name)

                last_batch_ts = batch[-1][0]
                if last_batch_ts < since:
                    break
                since = last_batch_ts + TIMEFRAME_MS

                if len(batch) < MAX_CANDLES_PER_CALL:
                    break
                time.sleep((exchange.rateLimit or 200) / 1000)

            logger.info(f"  {symbol}: {total} velas escritas/actualizadas")
        except Exception:
            logger.exception(f"  {symbol}: ERROR en backfill")


def print_coverage() -> None:
    logger.info("--- Cobertura real lograda ---")
    df = coverage_report()
    if df.empty:
        logger.info("  (sin datos)")
        return
    cols = ["asset_class", "symbol", "source", "rows", "oldest_date", "newest_date", "years_covered"]
    logger.info("\n" + df[cols].to_string(index=False))


if __name__ == "__main__":
    backfill_stocks()
    backfill_crypto()
    print_coverage()

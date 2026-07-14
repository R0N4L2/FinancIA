#!/usr/bin/env python3
"""Calcula KPIs financieros (capa Gold) para cada símbolo del watchlist y los
guarda como snapshot en la tabla `kpis` (append-only). Corrido en cada
daily_run.bat, cada fila queda con su computed_at — la evolución de un KPI
corrida a corrida sale de leer su historial ordenado por computed_at
(ver data/historical_db.py::get_kpi_history), sin lógica extra de "delta".

KPIs omitidos deliberadamente por no tener fuente gratuita confiable que
respete su definición real: MVRV, NVT (requieren realized cap / volumen
on-chain en USD, solo disponibles en proveedores de pago), Tracking Error y
Premium/Discount a NAV (requieren feed de NAV/índice de referencia), y todos
los KPIs de bonos/opciones/forex (no aplican al watchlist actual).
"""

import sys
import os
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config_loader import CONN, get_watchlist
from data.asset_types import classify_asset_type
from data.asset_kpis import (
    compute_universal_kpis,
    compute_beta,
    fetch_stock_fundamentals,
    fetch_etf_fundamentals,
    fetch_crypto_tvl,
    fetch_btc_active_addresses,
    fetch_circulating_supply,
)
from data.historical_db import query_ohlcv, save_kpis
from utils.logging_config import setup_logging

logger = setup_logging("compute_kpis")

MIN_ROWS_REQUIRED = 100
BENCHMARK_CRYPTO = ("crypto", "BTC/USDT")
BENCHMARK_STOCK = ("stock", "SPY")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row(computed_at, asset_class, asset_type, symbol, kpi_name, value, unit, source) -> dict:
    return {
        "computed_at": computed_at, "asset_class": asset_class, "asset_type": asset_type,
        "symbol": symbol, "kpi_name": kpi_name, "kpi_value": value, "kpi_unit": unit, "source": source,
    }


def _returns_of(df) -> "pd.Series":
    return df.set_index("date")["close"].astype(float).pct_change().dropna()


def _process(asset_class: str, symbol: str, benchmark_returns, computed_at: str) -> list[dict]:
    df = query_ohlcv(asset_class, symbol, "1d")
    if len(df) < MIN_ROWS_REQUIRED:
        logger.warning(f"  {symbol}: solo {len(df)} velas locales, se necesitan >= {MIN_ROWS_REQUIRED}. Se omite.")
        return []

    asset_type = classify_asset_type(asset_class, symbol)
    rows: list[dict] = []

    universal = compute_universal_kpis(df)
    for kpi_name, value in universal.items():
        unit = "%" if kpi_name.endswith("_pct") else "ratio"
        rows.append(_row(computed_at, asset_class, asset_type, symbol, kpi_name, value, unit, "ohlcv"))

    beta = compute_beta(_returns_of(df), benchmark_returns)
    if beta is not None:
        rows.append(_row(computed_at, asset_class, asset_type, symbol, "beta", beta, "ratio", "ohlcv"))

    if asset_type == "stock":
        fundamentals = fetch_stock_fundamentals(symbol)
        if "error" in fundamentals:
            logger.warning(f"  {symbol}: yfinance fundamentals error — {fundamentals['error']}")
        else:
            for kpi_name, d in fundamentals.items():
                rows.append(_row(computed_at, asset_class, asset_type, symbol, kpi_name, d["value"], d["unit"], "yfinance"))

    elif asset_type == "etf":
        fundamentals = fetch_etf_fundamentals(symbol)
        if "error" in fundamentals:
            logger.warning(f"  {symbol}: yfinance fundamentals error — {fundamentals['error']}")
        else:
            for kpi_name, d in fundamentals.items():
                rows.append(_row(computed_at, asset_class, asset_type, symbol, kpi_name, d["value"], d["unit"], "yfinance"))

    elif asset_type == "crypto":
        tvl = fetch_crypto_tvl(symbol)
        if tvl is not None:
            rows.append(_row(computed_at, asset_class, asset_type, symbol, "tvl_usd", tvl, "usd", "defillama"))

        if symbol.split("/")[0].upper() == "BTC":
            addresses = fetch_btc_active_addresses()
            if addresses is not None:
                rows.append(_row(computed_at, asset_class, asset_type, symbol, "active_addresses", addresses, "count", "blockchain_info"))

        supply = fetch_circulating_supply(symbol)
        if supply is not None:
            rows.append(_row(computed_at, asset_class, asset_type, symbol, "circulating_supply", supply, "count", "coingecko"))

    return rows


def main() -> None:
    logger.info("=== Cálculo de KPIs (capa Gold) ===")
    computed_at = _now()

    btc_df = query_ohlcv(*BENCHMARK_CRYPTO, "1d")
    crypto_benchmark_returns = _returns_of(btc_df) if len(btc_df) >= MIN_ROWS_REQUIRED else None
    spy_df = query_ohlcv(*BENCHMARK_STOCK, "1d")
    stock_benchmark_returns = _returns_of(spy_df) if len(spy_df) >= MIN_ROWS_REQUIRED else None

    all_rows: list[dict] = []

    for symbol in get_watchlist(CONN):
        try:
            all_rows.extend(_process("crypto", symbol, crypto_benchmark_returns, computed_at))
        except Exception:
            logger.exception(f"  {symbol}: ERROR calculando KPIs")

    for ticker in CONN.get("stocks_watchlist", []):
        try:
            all_rows.extend(_process("stock", ticker, stock_benchmark_returns, computed_at))
        except Exception:
            logger.exception(f"  {ticker}: ERROR calculando KPIs")

    n = save_kpis(all_rows)
    logger.info(f"  kpis: {n} filas guardadas ({computed_at})")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Corre el modelo ML (predict_future, sin costo de API de Claude) para cada
símbolo del watchlist usando el histórico local, y guarda la predicción para
poder comparar contra el precio real dentro de PREDICTION_PERIODS días
(ver evaluate_predictions.py).
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import PREDICTION_PERIODS
from config_loader import CONN, get_watchlist
from data.historical_db import query_ohlcv, log_prediction
from models.predictor import predict_future
from utils.logging_config import setup_logging

logger = setup_logging("log_predictions")

MIN_ROWS_REQUIRED = 100


def _log_for(asset_class: str, symbol: str) -> None:
    df = query_ohlcv(asset_class, symbol, "1d")
    if len(df) < MIN_ROWS_REQUIRED:
        logger.warning(
            f"  {symbol}: solo {len(df)} velas locales, se necesitan >= {MIN_ROWS_REQUIRED}. "
            f"Corré scripts/backfill_historical.py primero."
        )
        return

    try:
        # predict_future espera solo columnas OHLCV; query_ohlcv trae además ts/source/date.
        ohlcv_only = df[["open", "high", "low", "close", "volume"]]
        result = predict_future(ohlcv_only, days=PREDICTION_PERIODS)
        pred_id = log_prediction(
            asset_class=asset_class,
            symbol=symbol,
            horizon_days=PREDICTION_PERIODS,
            last_price=result["last_price"],
            predicted_price=result["predictions"][-1],
            direction=result["direction"],
            expected_change_pct=result["expected_change_pct"],
            model_mape_pct=result["model_mape_pct"],
        )
        logger.info(
            f"  {symbol}: predicción #{pred_id} — {result['direction']} "
            f"{result['expected_change_pct']:+.2f}% en {PREDICTION_PERIODS}d "
            f"(MAPE backtest {result['model_mape_pct']}%)"
        )
    except Exception:
        logger.exception(f"  {symbol}: ERROR generando predicción")


def main() -> None:
    logger.info("=== Log de predicciones diarias ===")
    for symbol in get_watchlist(CONN):
        _log_for("crypto", symbol)
    for ticker in CONN.get("stocks_watchlist", []):
        _log_for("stock", ticker)


if __name__ == "__main__":
    main()

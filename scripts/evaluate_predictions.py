#!/usr/bin/env python3
"""Completa el precio real de predicciones ya vencidas (target_date <= hoy) y
reporta KPIs agregados por símbolo: error % promedio y % de acierto de dirección.

Depende de que el histórico local (backfill_historical.py) esté al día hasta
la fecha objetivo de cada predicción — si no encuentra el precio real todavía,
la deja pendiente para la próxima corrida.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd

from data.historical_db import get_pending_predictions, query_ohlcv, fill_actual, predictions_kpis
from utils.logging_config import setup_logging

logger = setup_logging("evaluate_predictions")


def _actual_price_on_or_before(asset_class: str, symbol: str, target_date: str):
    df = query_ohlcv(asset_class, symbol, "1d")
    if df.empty:
        return None
    target_ts = pd.Timestamp(target_date, tz="UTC")
    eligible = df[df["date"] <= target_ts]
    if eligible.empty:
        return None
    return float(eligible["close"].iloc[-1])


def main() -> None:
    pending = get_pending_predictions()
    if pending.empty:
        logger.info("Sin predicciones pendientes de evaluar.")
    else:
        logger.info(f"Evaluando {len(pending)} predicciones vencidas...")
        for _, row in pending.iterrows():
            actual = _actual_price_on_or_before(row["asset_class"], row["symbol"], row["target_date"])
            if actual is None:
                logger.warning(
                    f"  #{row['id']} {row['symbol']}: sin precio real local todavía para "
                    f"{row['target_date']} — corré scripts/backfill_historical.py."
                )
                continue
            fill_actual(int(row["id"]), actual)
            error_pct = abs(row["predicted_price"] - actual) / actual * 100
            logger.info(
                f"  #{row['id']} {row['symbol']}: predicho={row['predicted_price']:.2f} "
                f"real={actual:.2f} error={error_pct:.2f}%"
            )

    logger.info("--- KPIs por símbolo (predicciones evaluadas) ---")
    kpis = predictions_kpis()
    if kpis.empty:
        logger.info("  (todavía no hay predicciones evaluadas)")
    else:
        logger.info("\n" + kpis.to_string(index=False))


if __name__ == "__main__":
    main()

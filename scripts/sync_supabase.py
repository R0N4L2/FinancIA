#!/usr/bin/env python3
"""Sincroniza la base histórica local (SQLite: velas OHLCV + predicciones ML)
hacia Supabase (Postgres), para que el dashboard Next.js en Vercel lea datos
en vivo. Idempotente vía upsert; correrlo varias veces no duplica filas.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from data.supabase_sync import init_schema, sync_ohlcv, sync_predictions, sync_kpis
from utils.logging_config import setup_logging

logger = setup_logging("sync_supabase")


def main() -> None:
    logger.info("=== Sync a Supabase ===")
    try:
        init_schema()
    except Exception:
        logger.exception("ERROR creando/verificando esquema en Supabase")
        return

    try:
        n = sync_ohlcv()
        logger.info(f"  ohlcv: {n} filas sincronizadas")
    except Exception:
        logger.exception("ERROR sincronizando ohlcv")

    try:
        n = sync_predictions()
        logger.info(f"  predictions: {n} filas sincronizadas")
    except Exception:
        logger.exception("ERROR sincronizando predictions")

    try:
        n = sync_kpis()
        logger.info(f"  kpis: {n} filas sincronizadas")
    except Exception:
        logger.exception("ERROR sincronizando kpis")


if __name__ == "__main__":
    main()

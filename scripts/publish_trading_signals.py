"""Publica el sentimiento de FinancIA de los pares de trading/trader-ia como voto del comité (cada 4h).

Usa Claude (agent/sentiment_analyzer.py): sin ANTHROPIC_API_KEY no hace nada.
Uso: python scripts/publish_trading_signals.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import ANTHROPIC_API_KEY  # noqa: E402
from utils.logging_config import setup_logging  # noqa: E402

SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"]
logger = setup_logging("publish_trading_signals")


def main() -> None:
    if not ANTHROPIC_API_KEY:
        logger.warning("ANTHROPIC_API_KEY vacía: no se publica sentimiento")
        return
    from agent.sentiment_analyzer import analyze_sentiment
    from data.trading_signals import publish

    for symbol in SYMBOLS:
        try:
            analysis = analyze_sentiment(symbol)
            ok = publish(symbol, analysis)
            logger.info("%s: %s %s", symbol, analysis.get("signal"), "publicado" if ok else "descartado (no válido)")
        except Exception:
            logger.exception("%s: fallo al analizar o publicar", symbol)


if __name__ == "__main__":
    main()

"""Señales de FinancIA para el consenso del bot con IA de trading/trader-ia.

El sentimiento (Claude sobre Fear & Greed, noticias, Reddit, CoinGecko y técnico) se publica como un voto
más en model.committee_views (source='financia_sentiment'). El bot lo registra con peso 0 hasta que su
acierto medido lo justifique. Un análisis fallido no es un voto (no se convierte en un 0 neutral).
"""

import math

import psycopg2

from config import TRADER_DB_DSN

SOURCE = "financia_sentiment"
_ACTIONS = {"COMPRAR": ("BUY", 1.0), "VENDER": ("SELL", -1.0), "MANTENER": ("HOLD", 0.0)}


def sentiment_vote(analysis: dict) -> tuple[str, float] | None:
    if "error" in analysis or analysis.get("signal") not in _ACTIONS:
        return None
    conf = analysis.get("confidence")
    if not isinstance(conf, (int, float)) or isinstance(conf, bool) or not math.isfinite(conf):
        return None
    action, sign = _ACTIONS[analysis["signal"]]
    return action, sign * min(1.0, max(0.0, conf / 100))


def publish(symbol: str, analysis: dict) -> bool:
    vote = sentiment_vote(analysis)
    if vote is None:
        return False
    conn = psycopg2.connect(TRADER_DB_DSN, connect_timeout=3)
    try:
        with conn, conn.cursor() as cur:
            cur.execute("INSERT INTO model.committee_views (symbol, action, confidence, regime, rationale, source) "
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        (symbol, vote[0], vote[1], analysis.get("risk_level"), analysis.get("summary"), SOURCE))
    finally:
        conn.close()
    return True

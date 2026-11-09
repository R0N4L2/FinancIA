"""Estrategia base + consenso de IA antes de cada compra (bot_ai del A/B).

Mismas señales que BaselineTrend. Antes de comprar:
1. Filtro obligatorio: memoria de casos parecidos (pgvector), el rendimiento a 24h de las 50 situaciones más
   parecidas con resultado ya conocido. Su voto debe llegar al umbral calibrado con 2024-2025 (DECISIONES.md).
   Si falta (sin base de datos, sin casos suficientes), no se compra.
2. Votos registrados con peso 0 hasta medir su acierto: comité (Claude, AirLLM) si opinó en las últimas 9h,
   sentimiento de FinancIA y filtro local por HTTP (solo si TRADER_AI_FILTER_URL está definido).
3. Predictor de FinancIA a 7 días: peso ganado por su acierto medido (0 hasta 30 predicciones evaluadas).
4. Consenso ponderado con veto y umbral por fuente (trader/consensus.py).
5. La capa de riesgo determinista de BaselineTrend tiene la última palabra.
Cada decisión se guarda en model.ai_decisions con todos los votos, para medir después cada fuente.
"""
import logging
import os
from datetime import datetime, timedelta

from BaselineTrend import BaselineTrend
from trader.ai_filter.client import ask_filter
from trader.bench.dataset import features
from trader.consensus import Vote, accuracy_weight, aggregate, predictor_vote
from trader.db import connect
from trader.memory.cases import case_vote

logger = logging.getLogger(__name__)

FILTER_URL = os.getenv("TRADER_AI_FILTER_URL", "")   # vacío: no se consulta el filtro local
FILTER_TIMEOUT_S = 30.0  # velas de 1h: 30 s de espera no cambian la entrada
# Peso ganado por acierto (DECISIONES.md): solo la memoria de casos tiene evidencia (calibrada en 2024-2025,
# mejora en 2026); el resto vota con peso 0 y queda registrado para medirlo en vivo.
WEIGHTS = {"case_memory": 1.0, "local_filter": 0.0, "committee:claude": 0.0, "committee:airllm": 0.0,
           "committee:financia_sentiment": 0.0}
REQUIRED = {"case_memory"}
GATES = {"case_memory": 0.63}   # umbral elegido solo con señales 2024-2025 (trader.bench.calibrate)
COMMITTEE_MAX_AGE = timedelta(hours=9)  # el comité se reúne cada 8h
PREDICTION_MAX_AGE = timedelta(hours=36)  # FinancIA predice una vez al día


class AIFilterTrend(BaselineTrend):

    def _signal(self, pair: str) -> dict | None:
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        btc, _ = self.dp.get_analyzed_dataframe("BTC/USDT", self.timeframe)
        if df.empty or btc.empty:
            return None
        f = features(df["close"], df["high"], df["low"], df["volume"]).iloc[-1]
        b = features(btc["close"], btc["high"], btc["low"], btc["volume"]).iloc[-1]
        if f.isna().any() or b.isna().any():
            return None
        return {"pair": pair, "features": f.to_dict(),
                "btc": b[["dist_ema200_pct", "change_24h_pct", "change_7d_pct"]].to_dict()}

    def _committee_votes(self, conn, pair: str, now: datetime) -> list[Vote]:
        if conn is None or not self._live():  # en backtest no hay opiniones históricas del comité
            return []
        with conn.cursor() as cur:
            cur.execute("SELECT DISTINCT ON (split_part(source, ':', 1)) split_part(source, ':', 1), confidence, "
                        "action FROM model.committee_views WHERE symbol = %s AND ts >= %s "
                        "ORDER BY split_part(source, ':', 1), ts DESC", (pair, now - COMMITTEE_MAX_AGE))
            return [Vote(f"committee:{src}", conf, action) for src, conf, action in cur.fetchall() if conf is not None]

    def _financia_predictor(self, conn, pair: str, now: datetime) -> tuple[list[Vote], float]:
        """Última predicción de FinancIA para el par y el peso que se ha ganado con su acierto."""
        if conn is None or not self._live():  # las predicciones guardadas son de hoy: mirarían al futuro
            return [], 0.0
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('financia.predictions')")
            if cur.fetchone()[0] is None:
                return [], 0.0
            cur.execute("SELECT expected_change_pct FROM financia.predictions WHERE asset_class = 'crypto' "
                        "AND symbol = %s AND created_at >= %s ORDER BY created_at DESC LIMIT 1",
                        (pair, (now - PREDICTION_MAX_AGE).isoformat()))
            row = cur.fetchone()
            cur.execute("SELECT count(*), avg(CASE WHEN (actual_price > last_price) = (direction = 'bullish') "
                        "THEN 100.0 ELSE 0.0 END) FROM financia.predictions "
                        "WHERE asset_class = 'crypto' AND symbol = %s AND actual_price IS NOT NULL", (pair,))
            n, acc = cur.fetchone()
        vote = predictor_vote(row[0]) if row else None
        return ([vote] if vote else []), accuracy_weight(n, float(acc) if acc is not None else None)

    def _log(self, conn, pair: str, allowed: bool, decision, filter_vote: Vote | None,
             votes: list[Vote]) -> None:
        if conn is None or not self._live():  # en backtest no se registra: model.ai_decisions es del bot en vivo
            return
        try:
            conn.execute("INSERT INTO model.ai_decisions (bot, symbol, model_name, allowed, confidence, reason) "
                         "VALUES (%s, %s, %s, %s, %s, %s)",
                         ("bot_ai", pair, filter_vote.reason.split()[0] if filter_vote else "none",
                          allowed, decision.net,
                          decision.reason + " | " + " ".join(f"{v.source}={v.score:+.2f}" for v in votes)))
            conn.commit()
        except Exception as e:
            logger.warning("No se pudo registrar la decisión de IA: %s", e)

    def confirm_trade_entry(self, pair: str, order_type: str, amount: float, rate: float, time_in_force: str,
                            current_time: datetime, entry_tag: str | None, side: str, **kwargs) -> bool:
        # Freqtrade compra si este método lanza una excepción: cualquier error aquí significa NO comprar
        try:
            return self._ai_ok(pair, order_type, amount, rate, time_in_force, current_time, entry_tag, side, **kwargs)
        except Exception:
            logger.exception("IA %s: error en el consenso, no se compra", pair)
            return False

    def _ai_ok(self, pair: str, order_type: str, amount: float, rate: float, time_in_force: str,
               current_time: datetime, entry_tag: str | None, side: str, **kwargs) -> bool:
        signal = self._signal(pair)
        filter_vote = ask_filter(FILTER_URL, signal, FILTER_TIMEOUT_S) if (signal and FILTER_URL) else None
        conn = connect()
        try:
            predictor, predictor_weight = self._financia_predictor(conn, pair, current_time)
            memory = case_vote(conn, signal, current_time) if (conn is not None and signal) else None
            votes = (([filter_vote] if filter_vote else []) + self._committee_votes(conn, pair, current_time)
                     + predictor + ([memory] if memory else []))
            decision = aggregate(votes, {**WEIGHTS, "financia_predictor": predictor_weight}, REQUIRED, gates=GATES)
            allowed = decision.allow and super().confirm_trade_entry(
                pair, order_type, amount, rate, time_in_force, current_time, entry_tag, side, **kwargs)
            logger.info("IA %s: %s (%s)", pair, "COMPRA" if allowed else "NO", decision.reason)
            self._log(conn, pair, allowed, decision, filter_vote, votes)
            return allowed
        finally:
            if conn is not None:
                conn.close()

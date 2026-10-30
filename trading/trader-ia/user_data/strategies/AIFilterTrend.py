"""Estrategia base + consenso de IA antes de cada compra (bot_ai del A/B).

Mismas señales que BaselineTrend. Antes de comprar:
1. Filtro local (servicio aparte, límite 2,5 GB): voto obligatorio. Si falla o tarda >10 s, no se compra.
2. Comité de la capa lenta (Claude y/o LLM local con AirLLM), si opinó en las últimas 5h: voto opcional.
3. Consenso ponderado con veto (trader/consensus.py).
4. La capa de riesgo determinista de BaselineTrend tiene la última palabra.
Cada decisión se guarda en model.ai_decisions.
"""
import logging
import os
from datetime import datetime, timedelta

from BaselineTrend import BaselineTrend
from trader.ai_filter.client import ask_filter
from trader.bench.dataset import features
from trader.consensus import Vote, aggregate
from trader.db import connect

logger = logging.getLogger(__name__)

FILTER_URL = os.getenv("TRADER_AI_FILTER_URL", "http://127.0.0.1:8765")
FILTER_TIMEOUT_S = 10.0
WEIGHTS = {"local_filter": 1.0, "committee:claude": 2.0, "committee:airllm": 1.0}
REQUIRED = {"local_filter"}
COMMITTEE_MAX_AGE = timedelta(hours=5)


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

    def _log(self, conn, pair: str, allowed: bool, decision, filter_vote: Vote | None) -> None:
        if conn is None:
            return
        try:
            conn.execute("INSERT INTO model.ai_decisions (bot, symbol, model_name, allowed, confidence, reason) "
                         "VALUES (%s, %s, %s, %s, %s, %s)",
                         ("bot_ai", pair, filter_vote.reason.split()[0] if filter_vote else "none",
                          allowed, decision.net, decision.reason))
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
        filter_vote = ask_filter(FILTER_URL, signal, FILTER_TIMEOUT_S) if signal else None
        conn = connect()
        try:
            votes = ([filter_vote] if filter_vote else []) + self._committee_votes(conn, pair, current_time)
            decision = aggregate(votes, WEIGHTS, REQUIRED)
            allowed = decision.allow and super().confirm_trade_entry(
                pair, order_type, amount, rate, time_in_force, current_time, entry_tag, side, **kwargs)
            logger.info("IA %s: %s (%s)", pair, "COMPRA" if allowed else "NO", decision.reason)
            self._log(conn, pair, allowed, decision, filter_vote)
            return allowed
        finally:
            if conn is not None:
                conn.close()

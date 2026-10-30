"""Estrategia base SIN IA: seguimiento de tendencia con filtro de fuerza (ADX) y momento (RSI).

Es la referencia contra la que se mide todo lo demás: si una capa de IA no mejora
a esta estrategia en simulación, esa capa se desactiva.
"""
import logging
import sys
from datetime import datetime
from pathlib import Path

import talib.abstract as ta
from pandas import DataFrame

from freqtrade.enums import RunMode
from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # para importar el paquete trader/
from trader.risk_gate import RiskLimits, check_entry, estimate_slippage, is_fresh, load_snapshot, position_stake  # noqa: E402

logger = logging.getLogger(__name__)
LIMITS = RiskLimits()


class BaselineTrend(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    startup_candle_count = 220

    minimal_roi = {"0": 0.08, "720": 0.04, "1440": 0.02}
    stoploss = -0.05
    trailing_stop = True
    trailing_stop_positive = 0.015
    trailing_stop_positive_offset = 0.03
    trailing_only_offset_is_reached = True
    process_only_new_candles = True

    def populate_indicators(self, df: DataFrame, metadata: dict) -> DataFrame:
        df["ema20"] = ta.EMA(df, timeperiod=20)
        df["ema50"] = ta.EMA(df, timeperiod=50)
        df["ema200"] = ta.EMA(df, timeperiod=200)
        df["rsi"] = ta.RSI(df, timeperiod=14)
        df["adx"] = ta.ADX(df, timeperiod=14)
        df["atr_pct"] = ta.ATR(df, timeperiod=14) / df["close"]
        return df

    def populate_entry_trend(self, df: DataFrame, metadata: dict) -> DataFrame:
        df.loc[
            (df["close"] > df["ema200"])
            & (df["ema20"] > df["ema50"])
            & (df["ema20"].shift(1) <= df["ema50"].shift(1))  # cruce reciente, no persigue tendencias viejas
            & (df["rsi"].between(45, 70))
            & (df["adx"] > 20)
            & (df["volume"] > 0),
            ["enter_long", "enter_tag"],
        ] = (1, "ema_cross")
        return df

    def populate_exit_trend(self, df: DataFrame, metadata: dict) -> DataFrame:
        df.loc[
            ((df["ema20"] < df["ema50"]) & (df["ema20"].shift(1) >= df["ema50"].shift(1)))
            | (df["rsi"] > 80),
            ["exit_long", "exit_tag"],
        ] = (1, "trend_end")
        return df

    # ── Capa de riesgo determinista (igual para los dos bots del A/B) ──

    def _live(self) -> bool:
        # En backtest el snapshot de riesgo es de hoy y miraría al futuro: solo se usa en vivo/dry-run
        return self.dp.runmode in (RunMode.LIVE, RunMode.DRY_RUN)

    def _snapshot(self, now: datetime) -> dict | None:
        snap = load_snapshot(LIMITS.method) if self._live() else None
        return snap if is_fresh(snap, now, max_age_hours=48) else None

    def custom_stake_amount(self, pair: str, current_time: datetime, current_rate: float, proposed_stake: float,
                            min_stake: float | None, max_stake: float, leverage: float, entry_tag: str | None,
                            side: str, **kwargs) -> float:
        # Freqtrade usa el tamaño propuesto si este método falla: por eso cualquier error devuelve 0
        try:
            equity = self.wallets.get_total_stake_amount()
            stake = position_stake(pair, equity, proposed_stake, self._snapshot(current_time), LIMITS,
                                   allow_missing=not self._live())
            return 0 if min_stake and stake < min_stake else min(stake, max_stake)
        except Exception:
            logger.exception("Riesgo %s: error al calcular el tamaño, no se opera", pair)
            return 0

    def _last_close(self, pair: str) -> float:
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        return float(df["close"].iloc[-1])

    def confirm_trade_entry(self, pair: str, order_type: str, amount: float, rate: float, time_in_force: str,
                            current_time: datetime, entry_tag: str | None, side: str, **kwargs) -> bool:
        # Freqtrade compra si este método lanza una excepción: cualquier error aquí significa NO comprar
        try:
            return self._risk_ok(pair, amount, rate, current_time)
        except Exception:
            logger.exception("Riesgo %s: error en el control de entrada, no se compra", pair)
            return False

    def _risk_ok(self, pair: str, amount: float, rate: float, current_time: datetime) -> bool:
        equity = self.wallets.get_total_stake_amount()
        open_trades = Trade.get_trades_proxy(is_open=True)
        open_exposure = sum(t.stake_amount for t in open_trades)
        midnight = current_time.replace(hour=0, minute=0, second=0, microsecond=0)
        realized = sum(t.close_profit_abs or 0 for t in Trade.get_trades_proxy(is_open=False, close_date=midnight))
        unrealized = sum(t.calc_profit(self._last_close(t.pair)) for t in open_trades)
        slippage = None
        if self._live():
            try:
                slippage = estimate_slippage(self.dp.orderbook(pair, 50)["asks"], amount * rate)
            except Exception as e:  # sin libro de órdenes no se puede medir el impacto: no se entra
                logger.warning("Riesgo %s: libro de órdenes no disponible (%s)", pair, e)
                return False
        daily = (realized + unrealized) / equity if equity else float("nan")
        ok, reason = check_entry(amount * rate, equity, open_exposure, daily, slippage, LIMITS)
        if not ok:
            logger.info("Riesgo bloquea %s: %s", pair, reason)
        return ok

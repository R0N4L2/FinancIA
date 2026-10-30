"""Estrategia base + predictor FreqAI (LightGBM).

Mismas reglas de entrada y salida que BaselineTrend, pero solo compra si el modelo predice
que el retorno medio de las próximas 12 velas supera el coste de la operación con margen.
FreqAI entrena con una ventana móvil de 90 días y se reentrena cada 24h (o cada 7 días en backtest).
"""
import talib.abstract as ta
from pandas import DataFrame

from BaselineTrend import BaselineTrend

MIN_PREDICTED_RETURN = 0.004  # 2x la comisión de ida y vuelta (0,1% + 0,1%)


class PredictorTrend(BaselineTrend):

    def feature_engineering_expand_all(self, df: DataFrame, period: int, metadata: dict, **kwargs) -> DataFrame:
        df["%-rsi-period"] = ta.RSI(df, timeperiod=period)
        df["%-mfi-period"] = ta.MFI(df, timeperiod=period)
        df["%-adx-period"] = ta.ADX(df, timeperiod=period)
        df["%-roc-period"] = ta.ROC(df, timeperiod=period)
        df["%-natr-period"] = ta.NATR(df, timeperiod=period)
        df["%-close_vs_ema-period"] = df["close"] / ta.EMA(df, timeperiod=period) - 1
        df["%-rel_volume-period"] = df["volume"] / df["volume"].rolling(period).mean()
        return df

    def feature_engineering_expand_basic(self, df: DataFrame, metadata: dict, **kwargs) -> DataFrame:
        df["%-pct_change"] = df["close"].pct_change()
        df["%-range"] = (df["high"] - df["low"]) / df["close"]
        return df

    def feature_engineering_standard(self, df: DataFrame, metadata: dict, **kwargs) -> DataFrame:
        df["%-day_of_week"] = df["date"].dt.dayofweek
        df["%-hour_of_day"] = df["date"].dt.hour
        return df

    def set_freqai_targets(self, df: DataFrame, metadata: dict, **kwargs) -> DataFrame:
        n = self.freqai_info["feature_parameters"]["label_period_candles"]
        df["&-ret"] = df["close"].shift(-n).rolling(n).mean() / df["close"] - 1
        return df

    def populate_indicators(self, df: DataFrame, metadata: dict) -> DataFrame:
        df = super().populate_indicators(df, metadata)
        return self.freqai.start(df, metadata, self)

    def populate_entry_trend(self, df: DataFrame, metadata: dict) -> DataFrame:
        df = super().populate_entry_trend(df, metadata)
        ok = (df["do_predict"] == 1) & (df["&-ret"] > MIN_PREDICTED_RETURN)
        df.loc[~ok, "enter_long"] = 0
        return df

import pandas as pd
import numpy as np
from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor
from sklearn.preprocessing import MinMaxScaler
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_percentage_error
import ta
from config import PREDICTION_PERIODS


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    # Indicadores técnicos
    df["rsi"] = ta.momentum.RSIIndicator(df["close"]).rsi()
    df["macd"] = ta.trend.MACD(df["close"]).macd()
    df["macd_signal"] = ta.trend.MACD(df["close"]).macd_signal()
    df["bb_high"] = ta.volatility.BollingerBands(df["close"]).bollinger_hband()
    df["bb_low"] = ta.volatility.BollingerBands(df["close"]).bollinger_lband()
    df["ema_20"] = ta.trend.EMAIndicator(df["close"], window=20).ema_indicator()
    df["ema_50"] = ta.trend.EMAIndicator(df["close"], window=50).ema_indicator()
    df["atr"] = ta.volatility.AverageTrueRange(df["high"], df["low"], df["close"]).average_true_range()
    # Features de precio
    df["returns"] = df["close"].pct_change()
    df["log_returns"] = np.log(df["close"] / df["close"].shift(1))
    df["volatility"] = df["returns"].rolling(14).std()
    # Lags
    for lag in [1, 3, 7, 14]:
        df[f"close_lag_{lag}"] = df["close"].shift(lag)
        df[f"volume_lag_{lag}"] = df["volume"].shift(lag)
    return df.dropna()


def train_predictor(df: pd.DataFrame) -> tuple:
    df = add_features(df)
    # El target es el RETORNO al día siguiente, no el precio absoluto: un modelo de
    # árboles no puede extrapolar más allá del rango de valores objetivo visto en
    # entrenamiento, así que prediciendo precio absoluto el modelo revierte hacia la
    # media de 10 años de historia apenas el activo está en máximos históricos (el caso
    # típico de una acción/ETF en tendencia alcista). El retorno es estacionario y no
    # tiene ese problema de escala.
    df["target_return"] = df["close"].shift(-1) / df["close"] - 1
    df = df.dropna(subset=["target_return"])
    feature_cols = [c for c in df.columns if c not in ["close", "target_return"]]
    X = df[feature_cols].values
    y = df["target_return"].values
    close_vals = df["close"].values

    scaler = MinMaxScaler()
    X_scaled = scaler.fit_transform(X)

    X_train, X_test, y_train, y_test, close_train, close_test = train_test_split(
        X_scaled, y, close_vals, test_size=0.2, shuffle=False
    )

    model = GradientBoostingRegressor(n_estimators=200, learning_rate=0.05, max_depth=4, random_state=42)
    model.fit(X_train, y_train)

    pred_returns = model.predict(X_test)
    pred_prices = close_test * (1 + pred_returns)
    actual_prices = close_test * (1 + y_test)
    mape = mean_absolute_percentage_error(actual_prices, pred_prices) * 100

    return model, scaler, feature_cols, mape


def predict_future(df: pd.DataFrame, days: int = PREDICTION_PERIODS) -> dict:
    model, scaler, feature_cols, mape = train_predictor(df)

    working_df = df.copy()
    last_price = df["close"].iloc[-1]
    current_price = last_price
    predictions = []

    for i in range(days):
        df_feat = add_features(working_df)
        last_row = df_feat[feature_cols].iloc[-1].values.reshape(1, -1)
        last_row_scaled = scaler.transform(last_row)
        pred_return = model.predict(last_row_scaled)[0]
        pred_price = current_price * (1 + pred_return)
        predictions.append(pred_price)

        # Vela sintética con el precio predicho, para recalcular indicadores reales
        # en la siguiente iteración (en vez de rotar el vector de features a ciegas).
        last_actual = working_df.iloc[-1]
        new_open = last_actual["close"]
        new_row = pd.DataFrame([{
            "open": new_open,
            "high": max(new_open, pred_price),
            "low": min(new_open, pred_price),
            "close": pred_price,
            "volume": last_actual["volume"],
        }])
        working_df = pd.concat([working_df, new_row], ignore_index=True)
        current_price = pred_price

    return {
        "predictions": predictions,
        "days": days,
        "last_price": last_price,
        "model_mape_pct": round(mape, 2),
        "direction": "bullish" if predictions[-1] > last_price else "bearish",
        "expected_change_pct": round((predictions[-1] - last_price) / last_price * 100, 2),
    }


def technical_analysis(df: pd.DataFrame) -> dict:
    df = add_features(df)
    last = df.iloc[-1]
    price = last["close"]

    signals = []
    if last["rsi"] < 30:
        signals.append("RSI oversold — posible rebote")
    elif last["rsi"] > 70:
        signals.append("RSI overbought — posible corrección")

    if last["macd"] > last["macd_signal"]:
        signals.append("MACD bullish crossover")
    else:
        signals.append("MACD bearish crossover")

    if price < last["bb_low"]:
        signals.append("Precio bajo banda de Bollinger inferior — soporte")
    elif price > last["bb_high"]:
        signals.append("Precio sobre banda de Bollinger superior — resistencia")

    trend = "alcista" if last["ema_20"] > last["ema_50"] else "bajista"

    return {
        "price": price,
        "rsi": round(last["rsi"], 2),
        "macd": round(last["macd"], 4),
        "ema_20": round(last["ema_20"], 2),
        "ema_50": round(last["ema_50"], 2),
        "volatility_14d": round(last["volatility"] * 100, 2),
        "trend": trend,
        "signals": signals,
    }

"""Dashboard web del Agente Financiero IA — Streamlit + Plotly."""

import sys
import warnings
warnings.filterwarnings("ignore")

import streamlit as st
import plotly.graph_objects as go
import plotly.express as px
from plotly.subplots import make_subplots
import pandas as pd
import numpy as np
from datetime import datetime

sys.path.insert(0, ".")
from config_loader import CONN, get_watchlist, get_enabled_exchanges, get_default_exchange
from data.market_data import fetch_ohlcv, fetch_ticker, fetch_orderbook, list_markets
from models.predictor import technical_analysis, predict_future, add_features
from exchanges.connector import get_paper_portfolio, get_paper_orders, place_paper_order
from data.sentiment import (
    get_fear_greed, get_crypto_news, get_crypto_news_multi, get_coingecko_sentiment,
    get_reddit_sentiment, get_global_market, get_trending_coins,
)
from data.market_news import get_stock_news
from data.historical_db import query_ohlcv, get_predictions, predictions_kpis
from agent.sentiment_analyzer import analyze_sentiment

# ── Configuración página ──────────────────────────────────────────────────────
st.set_page_config(
    page_title="Agente Financiero IA",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── CSS dark personalizado ────────────────────────────────────────────────────
st.markdown("""
<style>
    .metric-card {
        background: #1e2130;
        border: 1px solid #2d3250;
        border-radius: 10px;
        padding: 16px 20px;
        margin: 6px 0;
    }
    .metric-title { color: #8892b0; font-size: 12px; text-transform: uppercase; letter-spacing: 1px; }
    .metric-value { color: #ccd6f6; font-size: 26px; font-weight: 700; margin: 4px 0; }
    .metric-delta-pos { color: #64ffda; font-size: 14px; }
    .metric-delta-neg { color: #ff6b6b; font-size: 14px; }
    .signal-bull { background: #0d2b1e; border-left: 3px solid #64ffda; padding: 8px 12px; border-radius: 4px; margin: 4px 0; color: #64ffda; font-size: 13px; }
    .signal-bear { background: #2b0d0d; border-left: 3px solid #ff6b6b; padding: 8px 12px; border-radius: 4px; margin: 4px 0; color: #ff6b6b; font-size: 13px; }
    .signal-neu  { background: #1a1e2e; border-left: 3px solid #8892b0; padding: 8px 12px; border-radius: 4px; margin: 4px 0; color: #8892b0; font-size: 13px; }
    div[data-testid="stMetric"] { background: #1e2130; border-radius: 8px; padding: 12px; border: 1px solid #2d3250; }
</style>
""", unsafe_allow_html=True)

# ── Helpers de caché ──────────────────────────────────────────────────────────
@st.cache_data(ttl=60)
def cached_ticker(symbol, exchange):
    return fetch_ticker(symbol, exchange)

@st.cache_data(ttl=300)
def cached_ohlcv(symbol, timeframe, limit, exchange):
    return fetch_ohlcv(symbol, timeframe, limit, exchange)

@st.cache_data(ttl=300)
def cached_ta(symbol, exchange):
    df = cached_ohlcv(symbol, "1d", 200, exchange)
    return technical_analysis(df), df

@st.cache_data(ttl=600)
def cached_prediction(symbol, days, exchange):
    df = cached_ohlcv(symbol, "1d", 500, exchange)
    return predict_future(df, days)

@st.cache_data(ttl=30)
def cached_orderbook(symbol, exchange):
    return fetch_orderbook(symbol, exchange, depth=15)

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 📊 Agente Financiero IA")
    st.markdown("---")

    exchanges_enabled = get_enabled_exchanges(CONN) or [get_default_exchange(CONN)]
    exchange = st.selectbox("Exchange", options=exchanges_enabled, index=0)

    watchlist = get_watchlist(CONN)
    symbol = st.selectbox("Par de trading", options=watchlist, index=0)

    timeframe = st.selectbox(
        "Timeframe",
        options=CONN["timeframes"]["available"],
        index=CONN["timeframes"]["available"].index(CONN["timeframes"]["default"]),
    )

    limit = st.slider("Velas históricas", min_value=50, max_value=500, value=200, step=50)
    pred_days = st.slider("Días a predecir", min_value=1, max_value=30, value=CONN["predictionDays"])

    st.markdown("---")
    if st.button("🔄 Refrescar datos", use_container_width=True):
        st.cache_data.clear()

    st.markdown("---")
    st.markdown("### ⚙️ Conexiones activas")
    for ex_name, ex_cfg in CONN["exchanges"].items():
        status = "🟢" if ex_cfg.get("enabled") else "⚫"
        has_key = "🔑" if ex_cfg.get("apiKey") else ""
        st.markdown(f"{status} **{ex_name.capitalize()}** {has_key}")

    st.markdown("---")
    st.caption(f"Última actualización: {datetime.now().strftime('%H:%M:%S')}")

# ── Tabs principales ──────────────────────────────────────────────────────────
@st.cache_data(ttl=300)
def cached_fear_greed():
    return get_fear_greed()

@st.cache_data(ttl=300)
def cached_news(symbol):
    return get_crypto_news_multi(symbol, limit=20)

@st.cache_data(ttl=300)
def cached_stock_news(ticker):
    return get_stock_news(ticker, limit=15)

@st.cache_data(ttl=600)
def cached_history_db(asset_class, sym, timeframe="1d"):
    return query_ohlcv(asset_class, sym, timeframe)

@st.cache_data(ttl=300)
def cached_cg_sentiment(symbol):
    return get_coingecko_sentiment(symbol)

@st.cache_data(ttl=300)
def cached_reddit(symbol):
    return get_reddit_sentiment(symbol)

@st.cache_data(ttl=120)
def cached_global():
    return get_global_market()

@st.cache_data(ttl=300)
def cached_trending():
    return get_trending_coins()

@st.cache_data(ttl=600, show_spinner=False)
def cached_full_sentiment(symbol, exchange):
    return analyze_sentiment(symbol, exchange)

@st.cache_data(ttl=300)
def cached_predictions(asset_class, sym):
    return get_predictions(asset_class, sym)

@st.cache_data(ttl=300)
def cached_predictions_kpis(asset_class):
    return predictions_kpis(asset_class)

tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
    "📈 Precio & Velas",
    "🔬 Análisis Técnico",
    "🤖 Predicción ML",
    "📚 Order Book",
    "💼 Paper Trading",
    "🧠 Sentimiento & Señal",
    "🎯 Predicciones & KPIs",
])

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 1 — Precio & Velas
# ═══════════════════════════════════════════════════════════════════════════════
with tab1:
    try:
        ticker = cached_ticker(symbol, exchange)
        df_ohlcv = cached_ohlcv(symbol, timeframe, limit, exchange)

        # KPI row
        c1, c2, c3, c4, c5 = st.columns(5)
        price = ticker["price"]
        chg = ticker["change_24h"] or 0
        delta_color = "normal" if chg >= 0 else "inverse"

        c1.metric("💰 Precio", f"${price:,.4f}", f"{chg:+.2f}%")
        c2.metric("📈 Máx 24h", f"${ticker['high_24h']:,.4f}")
        c3.metric("📉 Mín 24h", f"${ticker['low_24h']:,.4f}")
        c4.metric("📊 Volumen 24h", f"${ticker['volume_24h']:,.0f}")
        c5.metric("📡 Spread", f"${(ticker['ask'] - ticker['bid']):.4f}")

        st.markdown("---")

        # Candlestick + Volumen
        fig = make_subplots(
            rows=2, cols=1,
            shared_xaxes=True,
            row_heights=[0.75, 0.25],
            vertical_spacing=0.03,
        )

        colors = ["#ff6b6b" if row["close"] < row["open"] else "#64ffda" for _, row in df_ohlcv.iterrows()]

        fig.add_trace(go.Candlestick(
            x=df_ohlcv.index,
            open=df_ohlcv["open"],
            high=df_ohlcv["high"],
            low=df_ohlcv["low"],
            close=df_ohlcv["close"],
            name="OHLCV",
            increasing_line_color="#64ffda",
            decreasing_line_color="#ff6b6b",
        ), row=1, col=1)

        fig.add_trace(go.Bar(
            x=df_ohlcv.index,
            y=df_ohlcv["volume"],
            name="Volumen",
            marker_color=colors,
            opacity=0.6,
        ), row=2, col=1)

        fig.update_layout(
            title=f"{symbol} — {timeframe} | {exchange.capitalize()}",
            template="plotly_dark",
            paper_bgcolor="#0e1117",
            plot_bgcolor="#0e1117",
            xaxis_rangeslider_visible=False,
            height=600,
            showlegend=False,
            margin=dict(l=10, r=10, t=40, b=10),
        )
        fig.update_xaxes(gridcolor="#1e2130")
        fig.update_yaxes(gridcolor="#1e2130")

        st.plotly_chart(fig, use_container_width=True)

        # Rendimiento acumulado
        df_ret = df_ohlcv.copy()
        df_ret["return_cum"] = (df_ret["close"] / df_ret["close"].iloc[0] - 1) * 100

        fig_ret = go.Figure()
        fig_ret.add_trace(go.Scatter(
            x=df_ret.index,
            y=df_ret["return_cum"],
            mode="lines",
            name="Rendimiento %",
            line=dict(color="#64ffda" if df_ret["return_cum"].iloc[-1] >= 0 else "#ff6b6b", width=2),
            fill="tozeroy",
            fillcolor="rgba(100,255,218,0.08)" if df_ret["return_cum"].iloc[-1] >= 0 else "rgba(255,107,107,0.08)",
        ))
        fig_ret.update_layout(
            title=f"Rendimiento Acumulado {symbol} ({len(df_ret)} velas)",
            template="plotly_dark",
            paper_bgcolor="#0e1117",
            plot_bgcolor="#0e1117",
            height=300,
            margin=dict(l=10, r=10, t=40, b=10),
            yaxis_ticksuffix="%",
        )
        fig_ret.update_xaxes(gridcolor="#1e2130")
        fig_ret.update_yaxes(gridcolor="#1e2130")
        st.plotly_chart(fig_ret, use_container_width=True)

    except Exception as e:
        st.error(f"Error al obtener datos: {e}")

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 2 — Análisis Técnico
# ═══════════════════════════════════════════════════════════════════════════════
with tab2:
    try:
        ta_result, df_ta = cached_ta(symbol, exchange)
        df_feat = add_features(df_ta)

        # KPIs técnicos
        col1, col2, col3, col4 = st.columns(4)
        rsi_val = ta_result["rsi"]
        rsi_color = "inverse" if rsi_val > 70 else ("normal" if rsi_val < 30 else "off")
        col1.metric("RSI (14)", f"{rsi_val:.1f}", "Oversold" if rsi_val < 30 else ("Overbought" if rsi_val > 70 else "Neutral"), delta_color=rsi_color)
        col2.metric("MACD", f"{ta_result['macd']:.4f}")
        col3.metric("EMA 20", f"${ta_result['ema_20']:,.2f}")
        col4.metric("EMA 50", f"${ta_result['ema_50']:,.2f}")

        col5, col6, col7, col8 = st.columns(4)
        col5.metric("Tendencia", ta_result["trend"].upper())
        col6.metric("Volatilidad 14d", f"{ta_result['volatility_14d']:.2f}%")
        col7.metric("BB Superior", f"${df_feat['bb_high'].iloc[-1]:,.2f}")
        col8.metric("BB Inferior", f"${df_feat['bb_low'].iloc[-1]:,.2f}")

        st.markdown("---")

        # Señales
        st.markdown("### 🚦 Señales de Trading")
        for sig in ta_result["signals"]:
            klass = "signal-bull" if any(w in sig.lower() for w in ["bull", "soporte", "rebote"]) \
                    else ("signal-bear" if any(w in sig.lower() for w in ["bear", "corrección", "resistencia"]) \
                    else "signal-neu")
            st.markdown(f'<div class="{klass}">▸ {sig}</div>', unsafe_allow_html=True)

        st.markdown("---")

        # RSI chart
        fig_rsi = make_subplots(rows=3, cols=1, shared_xaxes=True, row_heights=[0.5, 0.25, 0.25], vertical_spacing=0.04)

        fig_rsi.add_trace(go.Scatter(x=df_feat.index, y=df_feat["close"], name="Precio", line=dict(color="#64ffda", width=1.5)), row=1, col=1)
        fig_rsi.add_trace(go.Scatter(x=df_feat.index, y=df_feat["ema_20"], name="EMA20", line=dict(color="#ffd93d", width=1, dash="dash")), row=1, col=1)
        fig_rsi.add_trace(go.Scatter(x=df_feat.index, y=df_feat["ema_50"], name="EMA50", line=dict(color="#ff6b6b", width=1, dash="dot")), row=1, col=1)
        fig_rsi.add_trace(go.Scatter(x=df_feat.index, y=df_feat["bb_high"], name="BB+", line=dict(color="#8892b0", width=1, dash="dash"), showlegend=False), row=1, col=1)
        fig_rsi.add_trace(go.Scatter(x=df_feat.index, y=df_feat["bb_low"], name="BB-", line=dict(color="#8892b0", width=1, dash="dash"), fill="tonexty", fillcolor="rgba(136,146,176,0.05)", showlegend=False), row=1, col=1)

        rsi_colors = ["#ff6b6b" if v > 70 else ("#64ffda" if v < 30 else "#8892b0") for v in df_feat["rsi"]]
        fig_rsi.add_trace(go.Scatter(x=df_feat.index, y=df_feat["rsi"], name="RSI", line=dict(color="#a78bfa", width=1.5)), row=2, col=1)
        fig_rsi.add_hline(y=70, line_dash="dash", line_color="#ff6b6b", row=2, col=1)
        fig_rsi.add_hline(y=30, line_dash="dash", line_color="#64ffda", row=2, col=1)

        fig_rsi.add_trace(go.Scatter(x=df_feat.index, y=df_feat["macd"], name="MACD", line=dict(color="#64ffda", width=1.2)), row=3, col=1)
        fig_rsi.add_trace(go.Scatter(x=df_feat.index, y=df_feat["macd_signal"], name="Signal", line=dict(color="#ff6b6b", width=1.2, dash="dash")), row=3, col=1)
        macd_hist = df_feat["macd"] - df_feat["macd_signal"]
        fig_rsi.add_trace(go.Bar(x=df_feat.index, y=macd_hist, name="Histograma", marker_color=["#64ffda" if v >= 0 else "#ff6b6b" for v in macd_hist], opacity=0.6), row=3, col=1)

        fig_rsi.update_layout(template="plotly_dark", paper_bgcolor="#0e1117", plot_bgcolor="#0e1117", height=700, margin=dict(l=10, r=10, t=20, b=10))
        fig_rsi.update_xaxes(gridcolor="#1e2130")
        fig_rsi.update_yaxes(gridcolor="#1e2130")
        st.plotly_chart(fig_rsi, use_container_width=True)

        # Heatmap de correlación
        st.markdown("### 🗺️ Correlación de Indicadores")
        corr_cols = ["close", "rsi", "macd", "atr", "volatility", "returns"]
        corr_df = df_feat[corr_cols].dropna().corr()
        fig_corr = px.imshow(
            corr_df,
            color_continuous_scale="RdBu_r",
            zmin=-1, zmax=1,
            title="Matriz de correlación",
            template="plotly_dark",
        )
        fig_corr.update_layout(paper_bgcolor="#0e1117", plot_bgcolor="#0e1117", height=400, margin=dict(l=10, r=10, t=40, b=10))
        st.plotly_chart(fig_corr, use_container_width=True)

    except Exception as e:
        st.error(f"Error en análisis técnico: {e}")

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 3 — Predicción ML
# ═══════════════════════════════════════════════════════════════════════════════
with tab3:
    st.markdown("### 🤖 Predicción de Precio — Gradient Boosting")

    with st.spinner("Entrenando modelo ML..."):
        try:
            pred = cached_prediction(symbol, pred_days, exchange)
            df_hist = cached_ohlcv(symbol, "1d", 90, exchange)

            last_price = pred["last_price"]
            predictions = pred["predictions"]
            direction = pred["direction"]
            chg_pct = pred["expected_change_pct"]
            mape = pred["model_mape_pct"]

            # KPIs
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Precio actual", f"${last_price:,.2f}")
            c2.metric(f"Precio día {pred_days}", f"${predictions[-1]:,.2f}", f"{chg_pct:+.2f}%",
                      delta_color="normal" if chg_pct >= 0 else "inverse")
            c3.metric("Dirección", "🚀 ALCISTA" if direction == "bullish" else "📉 BAJISTA")
            c4.metric("Error modelo (MAPE)", f"{mape:.1f}%")

            st.markdown("---")

            # Gráfica histórico + predicción
            future_dates = pd.date_range(start=df_hist.index[-1], periods=pred_days + 1, freq="D")[1:]
            pred_series = pd.Series(predictions, index=future_dates)

            # Banda de incertidumbre (±MAPE)
            uncertainty = [p * mape / 100 for p in predictions]
            upper = [p + u for p, u in zip(predictions, uncertainty)]
            lower = [p - u for p, u in zip(predictions, uncertainty)]

            fig_pred = go.Figure()

            fig_pred.add_trace(go.Scatter(
                x=df_hist.index, y=df_hist["close"],
                name="Histórico", line=dict(color="#8892b0", width=1.5),
            ))
            fig_pred.add_trace(go.Scatter(
                x=future_dates, y=upper,
                name="Banda superior", line=dict(color="rgba(100,255,218,0)"),
                showlegend=False,
            ))
            fig_pred.add_trace(go.Scatter(
                x=future_dates, y=lower,
                name="Incertidumbre",
                line=dict(color="rgba(100,255,218,0)"),
                fill="tonexty",
                fillcolor="rgba(100,255,218,0.1)",
            ))
            fig_pred.add_trace(go.Scatter(
                x=future_dates, y=predictions,
                name=f"Predicción ({pred_days}d)",
                line=dict(color="#64ffda" if direction == "bullish" else "#ff6b6b", width=2.5, dash="dot"),
                mode="lines+markers",
                marker=dict(size=6),
            ))
            fig_pred.add_vline(x=str(df_hist.index[-1]), line_dash="dash", line_color="#8892b0", opacity=0.5)
            fig_pred.add_annotation(x=str(df_hist.index[-1]), y=last_price, text="Hoy", showarrow=True, arrowcolor="#8892b0", font=dict(color="#8892b0"))

            fig_pred.update_layout(
                title=f"Predicción ML — {symbol} — {pred_days} días",
                template="plotly_dark",
                paper_bgcolor="#0e1117",
                plot_bgcolor="#0e1117",
                height=500,
                margin=dict(l=10, r=10, t=40, b=10),
            )
            fig_pred.update_xaxes(gridcolor="#1e2130")
            fig_pred.update_yaxes(gridcolor="#1e2130")
            st.plotly_chart(fig_pred, use_container_width=True)

            # Tabla de predicciones diarias
            st.markdown("### 📅 Predicciones diarias")
            pred_table = pd.DataFrame({
                "Fecha": [d.strftime("%Y-%m-%d") for d in future_dates],
                "Precio Pred.": [f"${p:,.2f}" for p in predictions],
                "Δ vs hoy": [f"{(p - last_price) / last_price * 100:+.2f}%" for p in predictions],
                "Rango": [f"${lo:,.2f} – ${hi:,.2f}" for lo, hi in zip(lower, upper)],
            })
            st.dataframe(pred_table, use_container_width=True, hide_index=True)

        except Exception as e:
            st.error(f"Error en predicción: {e}")

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 4 — Order Book
# ═══════════════════════════════════════════════════════════════════════════════
with tab4:
    st.markdown("### 📚 Order Book en Tiempo Real")
    try:
        ob = cached_orderbook(symbol, exchange)
        bids = ob["bids"]
        asks = ob["asks"]

        col_b, col_a = st.columns(2)

        with col_b:
            st.markdown("#### 🟢 Compras (Bids)")
            bid_df = pd.DataFrame(bids, columns=["Precio", "Cantidad"])
            bid_df["Total USDT"] = bid_df["Precio"] * bid_df["Cantidad"]
            bid_df["Precio"] = bid_df["Precio"].apply(lambda x: f"${x:,.4f}")
            bid_df["Total USDT"] = bid_df["Total USDT"].apply(lambda x: f"${x:,.2f}")
            st.dataframe(bid_df, use_container_width=True, hide_index=True)

        with col_a:
            st.markdown("#### 🔴 Ventas (Asks)")
            ask_df = pd.DataFrame(asks, columns=["Precio", "Cantidad"])
            ask_df["Total USDT"] = ask_df["Precio"] * ask_df["Cantidad"]
            ask_df["Precio"] = ask_df["Precio"].apply(lambda x: f"${x:,.4f}")
            ask_df["Total USDT"] = ask_df["Total USDT"].apply(lambda x: f"${x:,.2f}")
            st.dataframe(ask_df, use_container_width=True, hide_index=True)

        st.markdown("---")

        # Gráfico de profundidad del mercado
        bid_prices = [b[0] for b in bids]
        bid_vols = [b[1] for b in bids]
        ask_prices = [a[0] for a in asks]
        ask_vols = [a[1] for a in asks]

        bid_cum = list(np.cumsum(bid_vols[::-1])[::-1])
        ask_cum = list(np.cumsum(ask_vols))

        fig_depth = go.Figure()
        fig_depth.add_trace(go.Scatter(
            x=bid_prices, y=bid_cum, name="Bids",
            line=dict(color="#64ffda", width=2),
            fill="tozeroy", fillcolor="rgba(100,255,218,0.15)",
        ))
        fig_depth.add_trace(go.Scatter(
            x=ask_prices, y=ask_cum, name="Asks",
            line=dict(color="#ff6b6b", width=2),
            fill="tozeroy", fillcolor="rgba(255,107,107,0.15)",
        ))
        fig_depth.update_layout(
            title="Profundidad del Mercado",
            template="plotly_dark",
            paper_bgcolor="#0e1117",
            plot_bgcolor="#0e1117",
            height=400,
            margin=dict(l=10, r=10, t=40, b=10),
            xaxis_title="Precio",
            yaxis_title="Volumen acumulado",
        )
        fig_depth.update_xaxes(gridcolor="#1e2130")
        fig_depth.update_yaxes(gridcolor="#1e2130")
        st.plotly_chart(fig_depth, use_container_width=True)

        # Presión compradora vs vendedora
        total_bid_vol = sum(b[0] * b[1] for b in bids)
        total_ask_vol = sum(a[0] * a[1] for a in asks)
        buy_pressure = total_bid_vol / (total_bid_vol + total_ask_vol) * 100

        st.markdown("### ⚖️ Presión Compradora vs Vendedora")
        col1, col2, col3 = st.columns(3)
        col1.metric("💚 Presión Compradora", f"{buy_pressure:.1f}%")
        col2.metric("🔴 Presión Vendedora", f"{100 - buy_pressure:.1f}%")
        col3.metric("Balance", "Compradores" if buy_pressure > 50 else "Vendedores")

    except Exception as e:
        st.error(f"Error en order book: {e}")

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 5 — Paper Trading
# ═══════════════════════════════════════════════════════════════════════════════
with tab5:
    st.markdown("### 💼 Paper Trading — Portafolio Virtual")
    st.info("Portafolio simulado con $10,000 USDT iniciales. Las órdenes no afectan fondos reales.")

    portfolio_data = get_paper_portfolio()
    portfolio = portfolio_data["portfolio"]
    orders = get_paper_orders()

    # Valorar portafolio
    total_value = portfolio.get("USDT", 0)
    portfolio_items = []
    for asset, qty in portfolio.items():
        if asset == "USDT":
            continue
        try:
            sym = f"{asset}/USDT"
            t = cached_ticker(sym, exchange)
            val = qty * t["price"]
            total_value += val
            portfolio_items.append({"Asset": asset, "Cantidad": qty, "Precio": t["price"], "Valor USDT": val})
        except:
            pass

    col1, col2, col3 = st.columns(3)
    initial = CONN["paper_trading"]["initial_balance_usdt"]
    col1.metric("💰 Valor Total", f"${total_value:,.2f}", f"{(total_value/initial - 1)*100:+.2f}%",
                delta_color="normal" if total_value >= initial else "inverse")
    col2.metric("💵 USDT libre", f"${portfolio.get('USDT', 0):,.2f}")
    col3.metric("📦 Órdenes ejecutadas", portfolio_data["orders_count"])

    st.markdown("---")

    # Pie chart portafolio
    if portfolio_items or portfolio.get("USDT", 0) > 0:
        pie_labels = [p["Asset"] for p in portfolio_items] + ["USDT"]
        pie_values = [p["Valor USDT"] for p in portfolio_items] + [portfolio.get("USDT", 0)]

        if sum(pie_values) > 0:
            fig_pie = go.Figure(go.Pie(
                labels=pie_labels,
                values=pie_values,
                hole=0.4,
                marker=dict(colors=["#64ffda", "#a78bfa", "#ffd93d", "#ff6b6b", "#4da6ff"][:len(pie_labels)]),
            ))
            fig_pie.update_layout(
                title="Composición del Portafolio",
                template="plotly_dark",
                paper_bgcolor="#0e1117",
                height=350,
                margin=dict(l=10, r=10, t=40, b=10),
            )
            st.plotly_chart(fig_pie, use_container_width=True)

    if portfolio_items:
        st.markdown("### 📊 Posiciones Abiertas")
        df_pos = pd.DataFrame(portfolio_items)
        df_pos["Precio"] = df_pos["Precio"].apply(lambda x: f"${x:,.4f}")
        df_pos["Valor USDT"] = df_pos["Valor USDT"].apply(lambda x: f"${x:,.2f}")
        st.dataframe(df_pos, use_container_width=True, hide_index=True)

    st.markdown("---")
    st.markdown("### 🛒 Nueva Orden")
    o_col1, o_col2, o_col3, o_col4 = st.columns(4)
    o_symbol = o_col1.selectbox("Par", get_watchlist(CONN), key="order_sym")
    o_side = o_col2.selectbox("Lado", ["buy", "sell"], key="order_side")
    o_amount = o_col3.number_input("Cantidad (base)", min_value=0.0001, value=0.01, step=0.001, format="%.4f")
    o_col4.markdown("<br>", unsafe_allow_html=True)
    if o_col4.button("✅ Ejecutar Orden", use_container_width=True):
        try:
            t = fetch_ticker(o_symbol, exchange)
            result = place_paper_order(o_symbol, o_side, o_amount, t["price"])
            if "error" in result:
                st.error(result["error"])
            else:
                st.success(f"✅ Orden ejecutada: {o_side.upper()} {o_amount} {o_symbol} @ ${t['price']:,.4f}")
                st.cache_data.clear()
        except Exception as e:
            st.error(str(e))

    if orders:
        st.markdown("### 📋 Historial de Órdenes")
        orders_df = pd.DataFrame(orders)
        orders_df["price"] = orders_df["price"].apply(lambda x: f"${x:,.4f}")
        orders_df["cost"] = orders_df["cost"].apply(lambda x: f"${x:,.2f}")
        st.dataframe(orders_df[["id", "symbol", "side", "amount", "price", "cost", "timestamp", "status"]],
                     use_container_width=True, hide_index=True)

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 6 — Sentimiento & Señal IA
# ═══════════════════════════════════════════════════════════════════════════════
with tab6:
    st.markdown("### 🧠 Sentimiento de Mercado + Señal IA")

    # ── Métricas globales siempre visibles ────────────────────────────────────
    try:
        gm = cached_global()
        fg = cached_fear_greed()
        tr = cached_trending()

        g1, g2, g3, g4, g5 = st.columns(5)
        mc = gm.get("total_market_cap_usd", 0)
        g1.metric("🌍 Market Cap Total", f"${mc/1e12:.2f}T", f"{gm.get('market_cap_change_24h', 0):+.2f}%",
                  delta_color="normal" if gm.get("market_cap_change_24h", 0) >= 0 else "inverse")
        g2.metric("₿ Dominancia BTC", f"{gm.get('btc_dominance', 0):.1f}%")
        g3.metric("Ξ Dominancia ETH", f"{gm.get('eth_dominance', 0):.1f}%")
        fg_val = fg.get("value", 50)
        fg_label = fg.get("label", "Neutro")
        fg_color = "inverse" if fg_val < 30 else ("normal" if fg_val > 70 else "off")
        g4.metric("😱 Fear & Greed", f"{fg_val} — {fg_label}", delta_color=fg_color)
        g5.metric("🔥 Cryptos activas", f"{gm.get('active_cryptos', 0):,}")
    except Exception as e:
        st.warning(f"Métricas globales no disponibles: {e}")

    st.markdown("---")

    # ── Fear & Greed histórico ─────────────────────────────────────────────────
    col_fg, col_trend = st.columns([2, 1])

    with col_fg:
        st.markdown("#### 📊 Fear & Greed Index — 7 días")
        try:
            fg_hist = fg.get("history_7d", [])
            if fg_hist:
                fg_df = pd.DataFrame(fg_hist)
                fg_df["date"] = pd.to_datetime(fg_df["date"].astype(int), unit="s")
                fg_colors = ["#ff6b6b" if v < 30 else ("#64ffda" if v > 70 else "#ffd93d") for v in fg_df["value"]]

                fig_fg = go.Figure()
                fig_fg.add_trace(go.Bar(
                    x=fg_df["date"], y=fg_df["value"],
                    marker_color=fg_colors,
                    text=fg_df["label"],
                    textposition="outside",
                ))
                fig_fg.add_hline(y=25, line_dash="dash", line_color="#ff6b6b", annotation_text="Miedo extremo")
                fig_fg.add_hline(y=75, line_dash="dash", line_color="#64ffda", annotation_text="Codicia extrema")
                fig_fg.update_layout(
                    template="plotly_dark", paper_bgcolor="#0e1117", plot_bgcolor="#0e1117",
                    height=280, margin=dict(l=10, r=10, t=10, b=10),
                    yaxis_range=[0, 100],
                )
                fig_fg.update_xaxes(gridcolor="#1e2130")
                fig_fg.update_yaxes(gridcolor="#1e2130")
                st.plotly_chart(fig_fg, use_container_width=True)

                # Gauge actual
                fig_gauge = go.Figure(go.Indicator(
                    mode="gauge+number+delta",
                    value=fg_val,
                    title={"text": "Fear & Greed Actual", "font": {"color": "#ccd6f6"}},
                    gauge={
                        "axis": {"range": [0, 100], "tickcolor": "#8892b0"},
                        "bar": {"color": "#64ffda" if fg_val > 60 else ("#ff6b6b" if fg_val < 40 else "#ffd93d")},
                        "steps": [
                            {"range": [0, 25],  "color": "#2b0d0d"},
                            {"range": [25, 45], "color": "#1e1a0d"},
                            {"range": [45, 55], "color": "#1a1e2e"},
                            {"range": [55, 75], "color": "#0d1e18"},
                            {"range": [75, 100],"color": "#0a2b1a"},
                        ],
                        "threshold": {"line": {"color": "white", "width": 2}, "value": fg_val},
                    },
                ))
                fig_gauge.update_layout(
                    template="plotly_dark", paper_bgcolor="#0e1117",
                    height=220, margin=dict(l=20, r=20, t=30, b=10),
                    font={"color": "#ccd6f6"},
                )
                st.plotly_chart(fig_gauge, use_container_width=True)
                st.caption(f"💡 {fg.get('interpretation', '')}")
        except Exception as e:
            st.error(f"Error Fear & Greed: {e}")

    with col_trend:
        st.markdown("#### 🔥 Trending Ahora")
        try:
            for i, coin in enumerate(tr[:7]):
                rank = coin.get("market_cap_rank", "?")
                st.markdown(f"**{i+1}.** {coin['name']} `{coin['symbol']}` — Rank #{rank}")
        except Exception as e:
            st.error(str(e))

    st.markdown("---")

    # ── Noticias + Sentimiento ────────────────────────────────────────────────
    col_news, col_social = st.columns([3, 2])

    with col_news:
        st.markdown(f"#### 📰 Noticias recientes — {symbol}")
        try:
            news = cached_news(symbol)
            for item in news[:12]:
                if "error" in item:
                    st.warning(str(item))
                    break
                votes = item.get("votes", {})
                pos = votes.get("positive", 0)
                neg = votes.get("negative", 0)
                total = pos + neg
                sentiment_icon = "🟢" if pos > neg else ("🔴" if neg > pos else "⚪")
                sentiment_bar = f"👍{pos} 👎{neg}" if total > 0 else ""
                source = item.get("source", "")
                pub = item.get("published", "")[:10]
                st.markdown(
                    f"{sentiment_icon} **{item['title']}**  \n"
                    f"<span style='color:#8892b0; font-size:12px'>{source} · {pub} · {sentiment_bar}</span>",
                    unsafe_allow_html=True,
                )
                st.markdown("---")
        except Exception as e:
            st.error(f"Error noticias: {e}")

    with col_social:
        st.markdown(f"#### 📱 Redes Sociales")
        try:
            cg = cached_cg_sentiment(symbol)
            if "error" not in cg:
                st.markdown("**CoinGecko Community**")
                c1, c2 = st.columns(2)
                c1.metric("👍 Bullish", f"{cg.get('sentiment_up_pct', 0):.0f}%")
                c2.metric("👎 Bearish", f"{cg.get('sentiment_down_pct', 0):.0f}%")
                st.metric("🐦 Twitter followers", f"{cg.get('twitter_followers', 0):,}")
                st.metric("👽 Reddit subscribers", f"{cg.get('reddit_subscribers', 0):,}")
                st.metric("🔴 Reddit activos 48h", f"{cg.get('reddit_active_48h', 0):,}")
                chg7 = cg.get("price_change_7d", 0)
                chg30 = cg.get("price_change_30d", 0)
                st.metric("📈 Cambio 7d", f"{chg7:+.2f}%", delta_color="normal" if chg7 >= 0 else "inverse")
                st.metric("📈 Cambio 30d", f"{chg30:+.2f}%", delta_color="normal" if chg30 >= 0 else "inverse")
        except Exception as e:
            st.error(f"CoinGecko: {e}")

        st.markdown("---")
        try:
            reddit = cached_reddit(symbol)
            if "error" not in reddit:
                st.markdown(f"**r/{reddit.get('subreddit')} — Top posts**")
                st.caption(f"Avg upvotes: {reddit.get('avg_upvotes', 0):,.0f}")
                for post in reddit.get("top_posts", [])[:5]:
                    st.markdown(f"• {post[:70]}{'...' if len(post) > 70 else ''}")
        except Exception as e:
            st.error(f"Reddit: {e}")

    st.markdown("---")

    # ── Noticias de mercados bursátiles ───────────────────────────────────────
    st.markdown("#### 📈 Noticias de Mercados Bursátiles")
    stocks_watchlist = CONN.get("stocks_watchlist", [])
    if stocks_watchlist:
        stock_ticker = st.selectbox("Acción / ETF", options=stocks_watchlist, key="stock_news_ticker")
        try:
            stock_news = cached_stock_news(stock_ticker)
            if stock_news and "error" not in stock_news[0]:
                for item in stock_news[:8]:
                    source = item.get("source", "")
                    pub = (item.get("published", "") or "")[:10]
                    st.markdown(
                        f"📄 **{item['title']}**  \n"
                        f"<span style='color:#8892b0; font-size:12px'>{source} · {pub}</span>",
                        unsafe_allow_html=True,
                    )
                    st.markdown("---")
            else:
                st.info(f"Sin noticias disponibles para {stock_ticker} en este momento.")
        except Exception as e:
            st.error(f"Error noticias bursátiles: {e}")
    else:
        st.info("No hay stocks_watchlist configurado en connections.json.")

    st.markdown("---")

    # ── Histórico de 10 años (base local) ─────────────────────────────────────
    st.markdown("#### 🗄️ Histórico de Largo Plazo (Base Local, hasta 10 años)")
    st.caption("Datos persistidos localmente vía `scripts/backfill_historical.py` — no depende de la API en vivo.")

    hcol1, hcol2 = st.columns(2)
    hist_asset_class = hcol1.selectbox("Clase de activo", options=["crypto", "stock"], key="hist_asset_class")
    hist_options = get_watchlist(CONN) if hist_asset_class == "crypto" else stocks_watchlist
    hist_symbol = hcol2.selectbox("Símbolo", options=hist_options, key="hist_symbol")

    try:
        df_hist_long = cached_history_db(hist_asset_class, hist_symbol)
        if df_hist_long.empty:
            st.info(f"Sin datos locales para {hist_symbol}. Corré `scripts/backfill_historical.py` para poblar la base.")
        else:
            years_span = (df_hist_long["date"].iloc[-1] - df_hist_long["date"].iloc[0]).days / 365.25
            hm1, hm2, hm3 = st.columns(3)
            hm1.metric("📅 Velas guardadas", f"{len(df_hist_long):,}")
            hm2.metric("🕰️ Cobertura real", f"{years_span:.1f} años")
            hm3.metric("💾 Fuente", df_hist_long["source"].iloc[-1])

            fig_long = go.Figure()
            fig_long.add_trace(go.Scatter(
                x=df_hist_long["date"], y=df_hist_long["close"],
                mode="lines", name=f"{hist_symbol} Close",
                line=dict(color="#a78bfa", width=1.5),
                fill="tozeroy", fillcolor="rgba(167,139,250,0.08)",
            ))
            fig_long.update_layout(
                title=f"{hist_symbol} — Histórico local ({hist_asset_class})",
                template="plotly_dark",
                paper_bgcolor="#0e1117",
                plot_bgcolor="#0e1117",
                height=400,
                margin=dict(l=10, r=10, t=40, b=10),
            )
            fig_long.update_xaxes(gridcolor="#1e2130")
            fig_long.update_yaxes(gridcolor="#1e2130")
            st.plotly_chart(fig_long, use_container_width=True)
    except Exception as e:
        st.error(f"Error histórico local: {e}")

    st.markdown("---")

    # ── SEÑAL IA PRINCIPAL ────────────────────────────────────────────────────
    st.markdown("### 🎯 Señal IA — COMPRAR / MANTENER / VENDER")
    st.caption("Claude analiza precio, técnicos, noticias, Fear & Greed, Reddit y CoinGecko para emitir una señal.")

    if st.button("🚀 Generar Señal IA", use_container_width=True, type="primary"):
        with st.spinner("Claude analizando todas las fuentes... (10-20 seg)"):
            try:
                cached_full_sentiment.clear()
                signal_data = cached_full_sentiment(symbol, exchange)

                signal = signal_data.get("signal", "MANTENER")
                confidence = signal_data.get("confidence", 0)
                sig_color = {"COMPRAR": "#64ffda", "MANTENER": "#ffd93d", "VENDER": "#ff6b6b"}.get(signal, "#8892b0")
                sig_emoji = {"COMPRAR": "🚀", "MANTENER": "⏸️", "VENDER": "📉"}.get(signal, "❓")

                # Señal principal
                st.markdown(f"""
                <div style="background:#1e2130; border:2px solid {sig_color}; border-radius:12px; padding:24px; text-align:center; margin:16px 0;">
                    <div style="font-size:48px">{sig_emoji}</div>
                    <div style="font-size:36px; font-weight:900; color:{sig_color}; margin:8px 0">{signal}</div>
                    <div style="color:#8892b0; font-size:14px">Confianza: {confidence}%</div>
                </div>
                """, unsafe_allow_html=True)

                s1, s2, s3, s4 = st.columns(4)
                s1.metric("🎯 Precio objetivo 7d", f"${signal_data.get('price_target_7d', 0):,.2f}")
                s2.metric("🛑 Stop Loss", f"${signal_data.get('stop_loss', 0):,.2f}")
                s3.metric("📰 Sentimiento Noticias", signal_data.get("news_sentiment", "—").capitalize())
                s4.metric("🌐 Sentimiento Social", signal_data.get("social_sentiment", "—").capitalize())

                st.markdown(f"**📝 Resumen:** {signal_data.get('summary', '')}")
                st.markdown(f"**⚡ Acción recomendada:** {signal_data.get('recommended_action', '')}")

                col_bull, col_bear = st.columns(2)
                with col_bull:
                    st.markdown("#### 🟢 Factores Alcistas")
                    for f in signal_data.get("bullish_factors", []):
                        st.markdown(f'<div class="signal-bull">▸ {f}</div>', unsafe_allow_html=True)
                with col_bear:
                    st.markdown("#### 🔴 Factores Bajistas")
                    for f in signal_data.get("bearish_factors", []):
                        st.markdown(f'<div class="signal-bear">▸ {f}</div>', unsafe_allow_html=True)

                risk = signal_data.get("risk_level", "medio")
                risk_color = {"bajo": "#64ffda", "medio": "#ffd93d", "alto": "#ff6b6b"}.get(risk, "#8892b0")
                st.markdown(f'<div style="margin-top:12px; color:{risk_color}; font-weight:600;">⚠️ Nivel de riesgo: {risk.upper()}</div>', unsafe_allow_html=True)
                st.caption("⚠️ Esta señal es orientativa y no constituye asesoramiento financiero. Opera siempre con gestión de riesgo.")

            except Exception as e:
                st.error(f"Error generando señal: {e}")
    else:
        st.info("Pulsa el botón para que Claude analice todas las fuentes y genere una señal de trading.")

with tab7:
    st.markdown("### 🎯 Predicciones & KPIs")
    st.caption(
        "Seguimiento de las predicciones diarias del modelo ML (`scripts/log_predictions.py`) "
        "vs. precio real (`scripts/evaluate_predictions.py`)."
    )

    kcol1, _ = st.columns(2)
    kpi_asset_class = kcol1.selectbox("Clase de activo (KPIs)", options=["Todas", "crypto", "stock"], key="kpi_asset_class")
    filter_class = None if kpi_asset_class == "Todas" else kpi_asset_class

    try:
        kpis_df = cached_predictions_kpis(filter_class)
        if kpis_df.empty:
            st.info(
                "Todavía no hay predicciones evaluadas. Corré `scripts/log_predictions.py` y esperá a que "
                "venza el horizonte (por defecto 7 días), luego `scripts/evaluate_predictions.py`."
            )
        else:
            st.markdown("#### 📊 KPIs por símbolo")
            st.dataframe(kpis_df, use_container_width=True, hide_index=True)
    except Exception as e:
        st.error(f"Error cargando KPIs: {e}")

    st.markdown("---")

    st.markdown("#### 📉 Predicho vs. Real")
    pcol1, pcol2 = st.columns(2)
    pred_asset_class = pcol1.selectbox("Clase de activo", options=["crypto", "stock"], key="pred_chart_asset_class")
    pred_options = get_watchlist(CONN) if pred_asset_class == "crypto" else CONN.get("stocks_watchlist", [])
    pred_symbol = pcol2.selectbox("Símbolo", options=pred_options, key="pred_chart_symbol")

    try:
        preds_df = cached_predictions(pred_asset_class, pred_symbol)
        if preds_df.empty:
            st.info(f"Sin predicciones registradas para {pred_symbol}. Corré `scripts/log_predictions.py` primero.")
        else:
            preds_df = preds_df.copy()
            preds_df["created_at"] = pd.to_datetime(preds_df["created_at"])
            preds_df["target_date"] = pd.to_datetime(preds_df["target_date"])

            evaluated = preds_df.dropna(subset=["actual_price"])
            n_pending = len(preds_df) - len(evaluated)

            mcol1, mcol2, mcol3 = st.columns(3)
            mcol1.metric("🔢 Predicciones totales", len(preds_df))
            mcol2.metric("✅ Evaluadas", len(evaluated))
            mcol3.metric("⏳ Pendientes", n_pending)

            fig_pred = go.Figure()
            fig_pred.add_trace(go.Scatter(
                x=preds_df["target_date"], y=preds_df["predicted_price"],
                mode="lines+markers", name="Predicho",
                line=dict(color="#a78bfa", width=2, dash="dot"),
            ))
            if not evaluated.empty:
                fig_pred.add_trace(go.Scatter(
                    x=evaluated["target_date"], y=evaluated["actual_price"],
                    mode="lines+markers", name="Real",
                    line=dict(color="#64ffda", width=2),
                ))
            fig_pred.update_layout(
                title=f"{pred_symbol} — Predicho vs. Real (horizonte {int(preds_df['horizon_days'].iloc[-1])}d)",
                template="plotly_dark",
                paper_bgcolor="#0e1117",
                plot_bgcolor="#0e1117",
                height=420,
                margin=dict(l=10, r=10, t=40, b=10),
            )
            fig_pred.update_xaxes(gridcolor="#1e2130", title="Fecha objetivo")
            fig_pred.update_yaxes(gridcolor="#1e2130", title="Precio")
            st.plotly_chart(fig_pred, use_container_width=True)

            st.markdown("#### 🗂️ Detalle de predicciones")
            display_cols = ["created_at", "target_date", "last_price", "predicted_price", "direction",
                             "expected_change_pct", "actual_price", "model_mape_pct"]
            st.dataframe(
                preds_df[display_cols].sort_values("created_at", ascending=False),
                use_container_width=True, hide_index=True,
            )
    except Exception as e:
        st.error(f"Error cargando predicciones: {e}")

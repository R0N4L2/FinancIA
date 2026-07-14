"""Cálculo de KPIs financieros por tipo de activo.

KPIs universales: calculados a partir del histórico OHLCV local, sin fuentes externas.
KPIs de acción/ETF: yfinance `.info` (ya es dependencia del proyecto).
KPIs on-chain de cripto: DefiLlama (TVL) y blockchain.info (direcciones activas, solo BTC),
ambos gratis y sin API key. MVRV y NVT se omiten deliberadamente: requieren "realized cap" y
volumen on-chain en USD que en la práctica solo ofrecen proveedores de pago (Glassnode/CoinMetrics
Pro) — no existe una fuente gratuita confiable para calcularlos según su definición real.
"""

import httpx
import numpy as np
import pandas as pd
import yfinance as yf
from ta.momentum import RSIIndicator

_TIMEOUT = 10
_TRADING_DAYS_PER_YEAR = 252

_TVL_CHAIN_MAP = {
    "ETH": "Ethereum", "SOL": "Solana", "BNB": "BSC", "ADA": "Cardano", "XRP": "XRPL",
}

_COINGECKO_ID_MAP = {
    "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana",
    "BNB": "binancecoin", "XRP": "ripple", "ADA": "cardano",
}


def _base_symbol(symbol: str) -> str:
    return symbol.split("/")[0].upper() if "/" in symbol else symbol.upper()


def compute_universal_kpis(df_ohlcv: pd.DataFrame) -> dict:
    """Volatilidad anualizada, drawdown máximo, Sharpe (risk-free=0%), RSI(14), rango del último día.
    Requiere columnas open/high/low/close ordenadas por fecha ascendente."""
    if df_ohlcv is None or len(df_ohlcv) < 15:
        return {}

    close = df_ohlcv["close"].astype(float)
    returns = close.pct_change().dropna()
    if returns.empty:
        return {}

    kpis = {}

    daily_std = returns.std()
    kpis["volatility_annualized_pct"] = round(float(daily_std * np.sqrt(_TRADING_DAYS_PER_YEAR) * 100), 2)

    cumulative = (1 + returns).cumprod()
    running_max = cumulative.cummax()
    drawdown = (cumulative - running_max) / running_max
    kpis["max_drawdown_pct"] = round(float(drawdown.min() * 100), 2)

    if daily_std > 0:
        # Risk-free rate asumido en 0% por simplicidad (no hay fuente de tasa libre de riesgo en el proyecto).
        kpis["sharpe_ratio"] = round(float((returns.mean() / daily_std) * np.sqrt(_TRADING_DAYS_PER_YEAR)), 2)

    if len(close) >= 15:
        rsi = RSIIndicator(close=close, window=14).rsi()
        last_rsi = rsi.dropna()
        if not last_rsi.empty:
            kpis["rsi_14"] = round(float(last_rsi.iloc[-1]), 2)

    last_row = df_ohlcv.iloc[-1]
    if last_row["close"]:
        kpis["daily_range_pct"] = round(float((last_row["high"] - last_row["low"]) / last_row["close"] * 100), 2)

    return kpis


def compute_beta(returns: pd.Series, benchmark_returns: pd.Series) -> float | None:
    """Beta vs. un benchmark (BTC/USDT para cripto, SPY para acciones/ETFs), alineado por índice."""
    aligned = pd.concat([returns, benchmark_returns], axis=1, join="inner").dropna()
    if len(aligned) < 15:
        return None
    asset_r, bench_r = aligned.iloc[:, 0], aligned.iloc[:, 1]
    variance = bench_r.var()
    if variance == 0:
        return None
    covariance = asset_r.cov(bench_r)
    return round(float(covariance / variance), 2)


def fetch_stock_fundamentals(ticker: str) -> dict:
    """PER, P/B, ROE, Dividend Yield, EV/EBITDA vía yfinance. Solo incluye lo que yfinance realmente devuelve.

    yfinance/Yahoo no son consistentes entre campos: `returnOnEquity` sigue viniendo como fracción
    (1.41 = 141% ROE), pero desde el cambio de API de Yahoo de 2024 `dividendYield` ya viene expresado
    directamente en % (0.34 = 0.34%, no 34%) — verificado contra AAPL/MSFT reales. Cada campo se
    convierte según su propio formato en vez de aplicar una heurística genérica "val<1 => *100".
    """
    try:
        info = yf.Ticker(ticker).info
    except Exception as e:
        return {"error": str(e)}

    out = {}

    per = info.get("trailingPE")
    if per is not None:
        out["per"] = {"value": round(float(per), 2), "unit": "ratio"}

    pb = info.get("priceToBook")
    if pb is not None:
        out["pb_ratio"] = {"value": round(float(pb), 2), "unit": "ratio"}

    roe = info.get("returnOnEquity")
    if roe is not None:
        out["roe_pct"] = {"value": round(float(roe) * 100, 2), "unit": "%"}

    div_yield = info.get("dividendYield")
    if div_yield is not None:
        out["dividend_yield_pct"] = {"value": round(float(div_yield), 2), "unit": "%"}

    ev_ebitda = info.get("enterpriseToEbitda")
    if ev_ebitda is not None:
        out["ev_ebitda"] = {"value": round(float(ev_ebitda), 2), "unit": "ratio"}

    return out


def fetch_etf_fundamentals(ticker: str) -> dict:
    """AUM y expense ratio (TER) vía yfinance, si están presentes (no todos los ETFs los exponen).

    `annualReportExpenseRatio` ya no lo puebla yfinance para la mayoría de ETFs (verificado contra
    SPY/QQQ reales); el campo vigente es `netExpenseRatio`, que Yahoo ya devuelve directamente en %
    (0.0945 = 0.0945%, no una fracción a multiplicar por 100)."""
    try:
        info = yf.Ticker(ticker).info
    except Exception as e:
        return {"error": str(e)}

    out = {}
    aum = info.get("totalAssets")
    if aum is not None:
        out["etf_aum_usd"] = {"value": float(aum), "unit": "usd"}
    ter = info.get("netExpenseRatio")
    if ter is not None:
        out["etf_expense_ratio_pct"] = {"value": round(float(ter), 4), "unit": "%"}
    return out


def fetch_crypto_tvl(symbol: str) -> float | None:
    """TVL (USD) de la chain vía DefiLlama, sin API key. BTC no tiene chain DeFi real -> None."""
    base = _base_symbol(symbol)
    chain = _TVL_CHAIN_MAP.get(base)
    if not chain:
        return None
    try:
        r = httpx.get(f"https://api.llama.fi/v2/historicalChainTvl/{chain}", timeout=_TIMEOUT)
        data = r.json()
        if not data:
            return None
        return float(data[-1]["tvl"])
    except Exception:
        return None


def fetch_btc_active_addresses() -> int | None:
    """Direcciones activas diarias de Bitcoin vía blockchain.info. Única fuente gratuita confiable
    de este proyecto para DAA — no existe equivalente gratis para ETH/SOL/ADA/XRP/BNB."""
    try:
        r = httpx.get(
            "https://api.blockchain.info/charts/n-unique-addresses?timespan=2days&format=json",
            timeout=_TIMEOUT,
        )
        values = r.json().get("values", [])
        if not values:
            return None
        return int(values[-1]["y"])
    except Exception:
        return None


def fetch_circulating_supply(symbol: str) -> float | None:
    """Oferta circulante actual vía CoinGecko (mismo patrón que data/sentiment.py)."""
    base = _base_symbol(symbol)
    coin_id = _COINGECKO_ID_MAP.get(base)
    if not coin_id:
        return None
    try:
        r = httpx.get(
            f"https://api.coingecko.com/api/v3/coins/{coin_id}"
            "?localization=false&tickers=false&market_data=true&community_data=false&developer_data=false",
            timeout=_TIMEOUT,
        )
        supply = r.json().get("market_data", {}).get("circulating_supply")
        return float(supply) if supply is not None else None
    except Exception:
        return None

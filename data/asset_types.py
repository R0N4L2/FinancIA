"""Clasificación de símbolos por tipo de activo, para saber qué KPIs aplican a cada uno."""

from config_loader import CONN

_ETF_TICKERS = set(CONN.get("etf_tickers", []))


def classify_asset_type(asset_class: str, symbol: str) -> str:
    """'crypto' | 'stock' | 'etf'. asset_class='stock' + símbolo en etf_tickers => 'etf'."""
    if asset_class == "crypto":
        return "crypto"
    if symbol in _ETF_TICKERS:
        return "etf"
    return "stock"

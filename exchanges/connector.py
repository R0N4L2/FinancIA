import ccxt
from datetime import datetime
from config import EXCHANGES, DEFAULT_EXCHANGE
from data.market_data import get_exchange

# Paper trading portfolio (en memoria)
_paper_portfolio: dict = {"USDT": 10000.0}
_paper_orders: list = []


def place_paper_order(symbol: str, side: str, amount: float, price: float) -> dict:
    base, quote = symbol.split("/")
    order = {
        "id": f"paper_{len(_paper_orders)+1}",
        "symbol": symbol,
        "side": side,
        "amount": amount,
        "price": price,
        "cost": amount * price,
        "timestamp": datetime.utcnow().isoformat(),
        "status": "closed",
        "type": "market",
    }

    if side == "buy":
        cost = amount * price
        if _paper_portfolio.get("USDT", 0) < cost:
            return {"error": f"Fondos insuficientes. Disponible: {_paper_portfolio.get('USDT', 0):.2f} USDT"}
        _paper_portfolio["USDT"] = _paper_portfolio.get("USDT", 0) - cost
        _paper_portfolio[base] = _paper_portfolio.get(base, 0) + amount

    elif side == "sell":
        if _paper_portfolio.get(base, 0) < amount:
            return {"error": f"Balance insuficiente de {base}. Disponible: {_paper_portfolio.get(base, 0)}"}
        _paper_portfolio[base] = _paper_portfolio.get(base, 0) - amount
        _paper_portfolio["USDT"] = _paper_portfolio.get("USDT", 0) + amount * price

    _paper_orders.append(order)
    return order


def get_paper_portfolio() -> dict:
    return {"portfolio": _paper_portfolio, "orders_count": len(_paper_orders)}


def get_paper_orders() -> list:
    return _paper_orders[-10:]  # últimas 10 órdenes


def place_real_order(symbol: str, side: str, amount: float, exchange_name: str = DEFAULT_EXCHANGE) -> dict:
    """Ejecuta orden real — requiere API keys con permisos de trading."""
    exchange = get_exchange(exchange_name)
    if side == "buy":
        order = exchange.create_market_buy_order(symbol, amount)
    else:
        order = exchange.create_market_sell_order(symbol, amount)
    return order


def list_supported_exchanges() -> list[str]:
    return ["binance", "coinbase", "kraken", "okx", "bybit", "kucoin", "huobi", "gate", "mexc"]

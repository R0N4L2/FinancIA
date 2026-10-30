"""Límites duros de riesgo. Se aplican siempre, digan lo que digan los modelos."""
from .config import CryptoSettings
from .models import Order, RiskReview, TradeDecision


def protective_exits(portfolio: dict) -> list[Order]:
    """Stop-loss y take-profit por ATR: ventas automáticas sin pasar por los agentes."""
    exits = []
    for sym, p in portfolio["positions"].items():
        if p["price"] <= p["stop_price"]:
            exits.append(Order(symbol=sym, side="SELL", reason=f"Stop-loss: {p['price']} <= {p['stop_price']:.4f}"))
        elif p["price"] >= p["take_profit_price"]:
            exits.append(Order(symbol=sym, side="SELL",
                               reason=f"Take-profit: {p['price']} >= {p['take_profit_price']:.4f}"))
    return exits


def enforce_limits(s: CryptoSettings, review: RiskReview, decisions: list[TradeDecision],
                   portfolio: dict, skip: set[str]) -> tuple[list[Order], list[str]]:
    decision_by_symbol = {d.symbol.upper(): d for d in decisions}
    equity, cash = portfolio["equity"], portfolio["cash"]
    positions = portfolio["positions"]
    exposure = portfolio["exposure_usd"]
    daily_loss_hit = equity < portfolio["start_of_day_equity"] * (1 - s.max_daily_loss_pct)

    orders: list[Order] = []
    rejected: list[str] = []
    seen = set(skip)  # símbolos que ya salieron por stop/take-profit este ciclo

    for o in review.orders:
        sym = o.symbol.upper()
        if sym in seen:
            rejected.append(f"{sym}: ya tiene una orden en este ciclo")
            continue
        seen.add(sym)
        if sym not in s.symbols:
            rejected.append(f"{sym}: no está en la lista de símbolos permitidos")
            continue

        if o.side == "SELL":
            if sym not in positions:
                rejected.append(f"{sym}: SELL sin posición abierta")
                continue
            orders.append(Order(symbol=sym, side="SELL", reason=o.reason))
            continue

        d = decision_by_symbol.get(sym)
        if daily_loss_hit:
            rejected.append(f"{sym}: pérdida diaria máxima alcanzada, compras bloqueadas")
            continue
        if not d or d.action != "BUY" or d.confidence < s.min_confidence:
            rejected.append(f"{sym}: el trader no respalda la compra con confianza suficiente")
            continue

        current = positions.get(sym, {}).get("market_value", 0.0)
        notional = min(max(o.size_pct, 0.0) * equity,
                       s.max_position_pct * equity - current,
                       s.max_total_exposure_pct * equity - exposure,
                       cash)
        if notional < s.min_order_usd:
            rejected.append(f"{sym}: sin margen dentro de los límites de posición/exposición o sin efectivo")
            continue
        cash -= notional
        exposure += notional
        orders.append(Order(symbol=sym, side="BUY", notional_usd=round(notional, 2), reason=o.reason))

    return orders, rejected

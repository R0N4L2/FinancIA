"""Brokers de paper trading: simulador local o cuenta paper de Alpaca."""
import json
from datetime import date, datetime
from pathlib import Path

from .models import Order


class LocalPaperBroker:
    """Simula una cuenta con dinero ficticio y guarda el estado en un JSON."""

    def __init__(self, state_file: Path, initial_cash: float):
        self.state_file = state_file
        if state_file.exists():
            self.state = json.loads(state_file.read_text())
        else:
            self.state = {"cash": initial_cash, "positions": {}, "day": None,
                          "start_of_day_equity": initial_cash, "fills": []}

    def _save(self) -> None:
        self.state_file.write_text(json.dumps(self.state, indent=2))

    def portfolio(self, prices: dict[str, float]) -> dict:
        positions = {}
        for sym, pos in self.state["positions"].items():
            price = prices.get(sym, pos["avg_price"])
            positions[sym] = {"qty": pos["qty"], "avg_price": pos["avg_price"],
                              "market_value": round(pos["qty"] * price, 2)}
        equity = self.state["cash"] + sum(p["market_value"] for p in positions.values())

        today = date.today().isoformat()
        if self.state["day"] != today:
            self.state["day"] = today
            self.state["start_of_day_equity"] = equity
            self._save()

        return {"cash": round(self.state["cash"], 2), "equity": round(equity, 2),
                "start_of_day_equity": round(self.state["start_of_day_equity"], 2),
                "positions": positions}

    def submit(self, order: Order, price: float) -> dict:
        positions = self.state["positions"]
        if order.side == "BUY":
            notional = min(order.notional_usd, self.state["cash"])
            qty = notional / price
            pos = positions.get(order.symbol, {"qty": 0.0, "avg_price": price})
            total_qty = pos["qty"] + qty
            pos["avg_price"] = (pos["qty"] * pos["avg_price"] + qty * price) / total_qty
            pos["qty"] = total_qty
            positions[order.symbol] = pos
            self.state["cash"] -= notional
        else:
            pos = positions.pop(order.symbol)
            qty = pos["qty"]
            notional = qty * price
            self.state["cash"] += notional

        fill = {"time": datetime.now().isoformat(timespec="seconds"), "symbol": order.symbol,
                "side": order.side, "qty": round(qty, 6), "price": price,
                "notional": round(notional, 2), "reason": order.reason}
        self.state["fills"].append(fill)
        self._save()
        return fill


class AlpacaPaperBroker:
    """Usa la cuenta paper de Alpaca (paper=True está fijado en el código)."""

    def __init__(self, api_key: str, secret_key: str):
        from alpaca.trading.client import TradingClient
        self.client = TradingClient(api_key, secret_key, paper=True)

    def portfolio(self, prices: dict[str, float]) -> dict:
        acct = self.client.get_account()
        positions = {p.symbol: {"qty": float(p.qty), "avg_price": float(p.avg_entry_price),
                                "market_value": float(p.market_value)}
                     for p in self.client.get_all_positions()}
        return {"cash": float(acct.cash), "equity": float(acct.equity),
                "start_of_day_equity": float(acct.last_equity), "positions": positions}

    def submit(self, order: Order, price: float) -> dict:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest

        if order.side == "BUY":
            result = self.client.submit_order(MarketOrderRequest(
                symbol=order.symbol, notional=round(order.notional_usd, 2),
                side=OrderSide.BUY, time_in_force=TimeInForce.DAY))
        else:
            result = self.client.close_position(order.symbol)
        return {"time": datetime.now().isoformat(timespec="seconds"), "symbol": order.symbol,
                "side": order.side, "notional": round(order.notional_usd, 2),
                "alpaca_order_id": str(result.id), "status": str(result.status), "reason": order.reason}

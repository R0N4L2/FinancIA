"""Broker de paper trading cripto: dinero ficticio, con comisiones, deslizamiento y stops."""
import json
from datetime import date, datetime, timezone
from pathlib import Path

from .models import Order


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class CryptoPaperBroker:
    def __init__(self, state_file: Path, initial_cash: float, fee_pct: float, slippage_pct: float,
                 stop_loss_atr: float, take_profit_atr: float):
        self.state_file = state_file
        self.fee_pct, self.slippage_pct = fee_pct, slippage_pct
        self.stop_loss_atr, self.take_profit_atr = stop_loss_atr, take_profit_atr
        if state_file.exists():
            self.state = json.loads(state_file.read_text())
        else:
            self.state = {"initial_cash": initial_cash, "cash": initial_cash, "positions": {},
                          "day": None, "start_of_day_equity": initial_cash,
                          "fills": [], "equity_history": []}

    def save(self) -> None:
        self.state_file.write_text(json.dumps(self.state, indent=2))

    def portfolio(self, prices: dict[str, float]) -> dict:
        positions = {}
        for sym, p in self.state["positions"].items():
            price = prices.get(sym, p["entry_price"])
            positions[sym] = {**p, "price": price, "market_value": round(p["qty"] * price, 2),
                              "unrealized_pnl_pct": round((price / p["entry_price"] - 1) * 100, 2)}
        equity = self.state["cash"] + sum(p["market_value"] for p in positions.values())

        today = date.today().isoformat()
        if self.state["day"] != today:
            self.state["day"] = today
            self.state["start_of_day_equity"] = equity
            self.save()

        return {"cash": round(self.state["cash"], 2), "equity": round(equity, 2),
                "start_of_day_equity": round(self.state["start_of_day_equity"], 2),
                "exposure_usd": round(equity - self.state["cash"], 2), "positions": positions}

    def submit(self, order: Order, price: float, atr: float) -> dict:
        positions = self.state["positions"]
        if order.side == "BUY":
            notional = min(order.notional_usd, self.state["cash"])
            fill_price = price * (1 + self.slippage_pct)
            fee = notional * self.fee_pct
            qty = (notional - fee) / fill_price
            pos = positions.get(order.symbol, {"qty": 0.0, "entry_price": fill_price, "opened_at": _now()})
            total = pos["qty"] + qty
            pos["entry_price"] = (pos["qty"] * pos["entry_price"] + qty * fill_price) / total
            pos["qty"] = total
            pos["stop_price"] = pos["entry_price"] - self.stop_loss_atr * atr
            pos["take_profit_price"] = pos["entry_price"] + self.take_profit_atr * atr
            positions[order.symbol] = pos
            self.state["cash"] -= notional
            pnl = None
        else:
            pos = positions.pop(order.symbol)
            qty = pos["qty"]
            fill_price = price * (1 - self.slippage_pct)
            gross = qty * fill_price
            fee = gross * self.fee_pct
            notional = gross - fee
            self.state["cash"] += notional
            pnl = round(notional - qty * pos["entry_price"], 2)

        fill = {"time": _now(), "symbol": order.symbol, "side": order.side, "qty": round(qty, 8),
                "price": round(fill_price, 6), "notional": round(notional, 2), "fee": round(fee, 2),
                "pnl": pnl, "reason": order.reason}
        self.state["fills"].append(fill)
        self.save()
        return fill

    def record_equity(self, equity: float, benchmark_price: float | None) -> None:
        self.state["equity_history"].append({"time": _now(), "equity": equity, "benchmark": benchmark_price})
        self.save()

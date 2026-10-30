"""Flujo de agentes con LangGraph: datos -> analista -> riesgo -> ejecutor."""
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from . import agents
from .config import Settings
from .market_data import get_snapshot


class TradingState(TypedDict, total=False):
    snapshots: list[dict]
    prices: dict[str, float]
    signals: list
    portfolio: dict
    review: Any
    orders: list
    rejected: list[str]
    fills: list[dict]
    errors: list[str]


def build_graph(settings: Settings, broker, dry_run: bool = False):
    def market_data_node(state: TradingState) -> TradingState:
        snapshots, errors = [], []
        for sym in settings.symbols:
            try:
                snapshots.append(get_snapshot(sym))
            except Exception as e:  # un símbolo sin datos no debe parar el ciclo
                errors.append(f"{sym}: {e}")
        prices = {s["symbol"]: s["last_close"] for s in snapshots}
        return {"snapshots": snapshots, "prices": prices, "errors": errors}

    def analyst_node(state: TradingState) -> TradingState:
        return {"signals": agents.analyst(settings, state["snapshots"])}

    def risk_node(state: TradingState) -> TradingState:
        portfolio = broker.portfolio(state["prices"])
        review = agents.risk_manager(settings, state["signals"], portfolio)
        orders, rejected = agents.enforce_limits(settings, review, state["signals"], portfolio)
        return {"portfolio": portfolio, "review": review, "orders": orders, "rejected": rejected}

    def executor_node(state: TradingState) -> TradingState:
        if dry_run:
            return {"fills": []}
        fills = [broker.submit(o, state["prices"][o.symbol]) for o in state["orders"]]
        return {"fills": fills}

    g = StateGraph(TradingState)
    g.add_node("market_data", market_data_node)
    g.add_node("analyst", analyst_node)
    g.add_node("risk", risk_node)
    g.add_node("executor", executor_node)
    g.add_edge(START, "market_data")
    g.add_conditional_edges("market_data", lambda s: "analyst" if s["snapshots"] else END)
    g.add_edge("analyst", "risk")
    g.add_edge("risk", "executor")
    g.add_edge("executor", END)
    return g.compile()

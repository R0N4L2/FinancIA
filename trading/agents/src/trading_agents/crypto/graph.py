"""Flujo de agentes cripto con LangGraph.

datos (+ sentimiento de titulares) -> guardia (stops) -> [analista técnico | analista de noticias] -> [alcista | bajista]
      -> trader -> gestor de riesgo + límites duros -> ejecutor -> reflexión (cada N ciclos)
"""
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from . import agents
from .broker import CryptoPaperBroker
from .config import CryptoSettings
from .data import get_market_context, get_snapshot, make_exchange
from .memory import Memory
from .risk import enforce_limits, protective_exits
from .sentiment import get_social_sentiment


class CryptoState(TypedDict, total=False):
    snapshots: list[dict]
    prices: dict[str, float]
    atrs: dict[str, float]
    context: dict
    errors: list[str]
    exit_fills: list[dict]
    technical: Any
    news: str
    bull_case: str
    bear_case: str
    portfolio: dict
    plan: Any
    review: Any
    orders: list
    rejected: list[str]
    fills: list[dict]
    lessons: list[str]


def build_crypto_graph(s: CryptoSettings, broker: CryptoPaperBroker, memory: Memory, dry_run: bool = False):
    exchange = make_exchange(s.exchange_id)
    benchmark = "BTC/USDT" if "BTC/USDT" in s.symbols else s.symbols[0]

    def market_data(state: CryptoState) -> CryptoState:
        snapshots, errors = [], []
        for sym in s.symbols:
            try:
                snapshots.append(get_snapshot(exchange, sym, s.timeframe))
            except Exception as e:  # un símbolo sin datos no para el ciclo
                errors.append(f"{sym}: {e}")
        context = get_market_context(s.symbols)
        if s.use_sentiment and snapshots:
            try:
                context["headline_sentiment"] = get_social_sentiment(s.symbols, s.sentiment_model, s.news_feeds)
            except Exception as e:  # opcional, como el resto del contexto
                errors.append(f"Sentimiento de titulares: {e}")
        return {"snapshots": snapshots, "errors": errors,
                "prices": {x["symbol"]: x["price"] for x in snapshots},
                "atrs": {x["symbol"]: x["atr"] for x in snapshots},
                "context": context}

    def guard(state: CryptoState) -> CryptoState:
        # Va antes que los agentes: los stops se ejecutan aunque falle una llamada a la IA
        exits = protective_exits(broker.portfolio(state["prices"]))
        if dry_run:
            return {"exit_fills": [{"symbol": o.symbol, "side": "SELL", "reason": o.reason, "dry_run": True}
                                   for o in exits]}
        return {"exit_fills": [broker.submit(o, state["prices"][o.symbol], state["atrs"][o.symbol]) for o in exits]}

    def technical(state: CryptoState) -> CryptoState:
        return {"technical": agents.technical_analyst(s, state["snapshots"], state["context"])}

    def news(state: CryptoState) -> CryptoState:
        return {"news": agents.news_analyst(s)}

    def bull(state: CryptoState) -> CryptoState:
        return {"bull_case": agents.bull_researcher(s, state["technical"], state["news"], state["context"])}

    def bear(state: CryptoState) -> CryptoState:
        return {"bear_case": agents.bear_researcher(s, state["technical"], state["news"], state["context"])}

    def trader(state: CryptoState) -> CryptoState:
        portfolio = broker.portfolio(state["prices"])
        journal = memory.recent_with_outcomes(state["prices"])
        return {"portfolio": portfolio, "plan": agents.trader(s, state, portfolio, journal, memory.lessons)}

    def risk(state: CryptoState) -> CryptoState:
        review = agents.risk_manager(s, state["plan"], state["portfolio"], state["snapshots"])
        skip = {f["symbol"] for f in state.get("exit_fills", [])}
        orders, rejected = enforce_limits(s, review, state["plan"].decisions, state["portfolio"], skip)
        return {"review": review, "orders": orders, "rejected": rejected}

    def executor(state: CryptoState) -> CryptoState:
        if dry_run:
            return {"fills": []}
        fills = [broker.submit(o, state["prices"][o.symbol], state["atrs"][o.symbol]) for o in state["orders"]]
        memory.record_decisions(state["plan"].decisions, state["prices"])
        broker.record_equity(broker.portfolio(state["prices"])["equity"], state["prices"].get(benchmark))
        return {"fills": fills}

    def reflect(state: CryptoState) -> CryptoState:
        result = agents.reflection(s, memory.recent_with_outcomes(state["prices"], n=60),
                                   broker.state["fills"], memory.lessons)
        memory.set_lessons(result.lessons)
        return {"lessons": memory.lessons}

    def should_reflect(state: CryptoState) -> str:
        return "reflect" if not dry_run and memory.cycles % s.reflect_every == 0 else END

    g = StateGraph(CryptoState)
    for name, fn in [("market_data", market_data), ("guard", guard), ("technical", technical), ("news", news),
                     ("bull", bull), ("bear", bear), ("trader", trader), ("risk", risk),
                     ("executor", executor), ("reflect", reflect)]:
        g.add_node(name, fn)

    g.add_edge(START, "market_data")
    g.add_conditional_edges("market_data", lambda st: "guard" if st["snapshots"] else END)
    g.add_edge("guard", "technical")
    g.add_edge("guard", "news")
    g.add_edge(["technical", "news"], "bull")
    g.add_edge(["technical", "news"], "bear")
    g.add_edge(["bull", "bear"], "trader")
    g.add_edge("trader", "risk")
    g.add_edge("risk", "executor")
    g.add_conditional_edges("executor", should_reflect)
    g.add_edge("reflect", END)
    return g.compile()

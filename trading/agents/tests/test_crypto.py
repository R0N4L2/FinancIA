from pathlib import Path

import pytest

from trading_agents.crypto import agents, graph
from trading_agents.crypto.broker import CryptoPaperBroker
from trading_agents.crypto.config import CryptoSettings
from trading_agents.crypto.memory import Memory
from trading_agents.crypto.metrics import performance
from trading_agents.crypto.models import (ApprovedOrder, Lessons, Order, RiskReview, TechnicalReport,
                                          TradeDecision, TraderPlan)
from trading_agents.crypto.risk import enforce_limits, protective_exits

SYMS = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]


@pytest.fixture
def s(tmp_path: Path) -> CryptoSettings:
    return CryptoSettings(model="claude-opus-5-5", exchange_id="binance", symbols=SYMS, timeframe="4h",
                          use_news=False, initial_cash=10_000, fee_pct=0.001, slippage_pct=0.0005,
                          max_position_pct=0.10, max_total_exposure_pct=0.25, max_daily_loss_pct=0.03,
                          min_confidence=0.6, stop_loss_atr=2.0, take_profit_atr=4.0, min_order_usd=10,
                          reflect_every=2, data_dir=tmp_path)


def pf(equity=10_000, start=10_000, cash=10_000, exposure=0.0, positions=None):
    return {"equity": equity, "start_of_day_equity": start, "cash": cash,
            "exposure_usd": exposure, "positions": positions or {}}


def dec(sym, action="BUY", conf=0.8, size=0.5):
    return TradeDecision(symbol=sym, action=action, confidence=conf, size_pct=size, rationale="t")


def buy(sym, size=0.5):
    return ApprovedOrder(symbol=sym, side="BUY", size_pct=size, reason="t")


def test_position_and_total_exposure_caps(s):
    review = RiskReview(orders=[buy("BTC/USDT"), buy("ETH/USDT"), buy("SOL/USDT")], summary="")
    orders, rejected = enforce_limits(s, review, [dec(x) for x in SYMS], pf(), skip=set())
    # 10% por posición, 25% de exposición total -> 1000 + 1000 + 500
    assert [o.notional_usd for o in orders] == [1000, 1000, 500] and rejected == []


def test_rejections(s):
    review = RiskReview(orders=[buy("BTC/USDT"), buy("DOGE/USDT"),
                                ApprovedOrder(symbol="ETH/USDT", side="SELL", size_pct=0, reason="t"),
                                buy("SOL/USDT")], summary="")
    orders, rejected = enforce_limits(s, review, [dec("BTC/USDT", conf=0.3)], pf(), skip={"SOL/USDT"})
    assert orders == [] and len(rejected) == 4


def test_daily_loss_blocks_buys(s):
    orders, rejected = enforce_limits(s, RiskReview(orders=[buy("BTC/USDT")], summary=""),
                                      [dec("BTC/USDT")], pf(equity=9_600), skip=set())
    assert orders == [] and "pérdida diaria" in rejected[0]


def test_broker_fees_slippage_and_atr_stops(s):
    b = CryptoPaperBroker(s.state_file, 10_000, 0.001, 0.0005, 2.0, 4.0)
    fill = b.submit(Order(symbol="BTC/USDT", side="BUY", notional_usd=1_000, reason="t"), price=100, atr=5)
    pos = b.state["positions"]["BTC/USDT"]
    assert fill["fee"] == 1.0 and pos["entry_price"] == pytest.approx(100.05)
    assert pos["stop_price"] == pytest.approx(90.05) and pos["take_profit_price"] == pytest.approx(120.05)

    assert [o.reason[:9] for o in protective_exits(b.portfolio({"BTC/USDT": 89}))] == ["Stop-loss"]
    assert [o.reason[:11] for o in protective_exits(b.portfolio({"BTC/USDT": 121}))] == ["Take-profit"]
    assert protective_exits(b.portfolio({"BTC/USDT": 105})) == []

    sell = b.submit(Order(symbol="BTC/USDT", side="SELL", reason="t"), price=110, atr=5)
    assert sell["pnl"] > 0 and b.state["positions"] == {}


def test_memory_outcomes_and_metrics(s):
    m = Memory(s.memory_file)
    m.record_decisions([dec("BTC/USDT")], {"BTC/USDT": 100})
    assert m.recent_with_outcomes({"BTC/USDT": 110})[0]["price_move_since_pct"] == 10.0

    state = {"initial_cash": 100, "fills": [], "equity_history": [
        {"time": "2026-01-01T00:00:00+00:00", "equity": 100, "benchmark": 50},
        {"time": "2026-01-01T04:00:00+00:00", "equity": 120, "benchmark": 55},
        {"time": "2026-01-01T08:00:00+00:00", "equity": 90, "benchmark": 60}]}
    perf = performance(state)
    assert perf["return_pct"] == -10 and perf["max_drawdown_pct"] == 25 and perf["btc_buy_and_hold_pct"] == 20


def test_full_graph_with_mocked_agents(s, monkeypatch):
    snap = lambda ex, sym, tf: {"symbol": sym, "price": 100.0, "atr": 5.0, "atr_pct": 5.0, "change_24h_pct": 1}
    monkeypatch.setattr(graph, "make_exchange", lambda _id: None)
    monkeypatch.setattr(graph, "get_snapshot", snap)
    monkeypatch.setattr(graph, "get_market_context", lambda syms: {})
    monkeypatch.setattr(agents, "technical_analyst",
                        lambda *a: TechnicalReport(views=[], market_regime="rango"))
    monkeypatch.setattr(agents, "news_analyst", lambda *a: "sin noticias")
    monkeypatch.setattr(agents, "bull_researcher", lambda *a: "alcista")
    monkeypatch.setattr(agents, "bear_researcher", lambda *a: "bajista")
    monkeypatch.setattr(agents, "trader", lambda *a: TraderPlan(decisions=[dec("BTC/USDT", size=0.05)], summary=""))
    monkeypatch.setattr(agents, "risk_manager",
                        lambda *a: RiskReview(orders=[buy("BTC/USDT", 0.05)], summary="ok"))
    monkeypatch.setattr(agents, "reflection", lambda *a: Lessons(lessons=["no perseguir subidas"]))

    broker = CryptoPaperBroker(s.state_file, s.initial_cash, s.fee_pct, s.slippage_pct, 2.0, 4.0)
    memory = Memory(s.memory_file)
    g = graph.build_crypto_graph(s, broker, memory)

    first = g.invoke({})
    assert first["fills"][0]["notional"] == 500 and "lessons" not in first
    second = g.invoke({})  # ciclo 2 -> toca reflexión (reflect_every=2)
    assert second["lessons"] == ["no perseguir subidas"]
    assert len(broker.state["equity_history"]) == 2 and memory.cycles == 2


def test_dry_run_changes_nothing(s, monkeypatch):
    monkeypatch.setattr(graph, "make_exchange", lambda _id: None)
    monkeypatch.setattr(graph, "get_snapshot", lambda ex, sym, tf: {"symbol": sym, "price": 100.0, "atr": 5.0,
                                                                    "atr_pct": 5.0, "change_24h_pct": 1})
    monkeypatch.setattr(graph, "get_market_context", lambda syms: {})
    monkeypatch.setattr(agents, "technical_analyst", lambda *a: TechnicalReport(views=[], market_regime="x"))
    monkeypatch.setattr(agents, "news_analyst", lambda *a: "")
    monkeypatch.setattr(agents, "bull_researcher", lambda *a: "")
    monkeypatch.setattr(agents, "bear_researcher", lambda *a: "")
    monkeypatch.setattr(agents, "trader", lambda *a: TraderPlan(decisions=[dec("BTC/USDT")], summary=""))
    monkeypatch.setattr(agents, "risk_manager", lambda *a: RiskReview(orders=[buy("BTC/USDT", 0.05)], summary=""))

    broker = CryptoPaperBroker(s.state_file, s.initial_cash, s.fee_pct, s.slippage_pct, 2.0, 4.0)
    memory = Memory(s.memory_file)
    state = graph.build_crypto_graph(s, broker, memory, dry_run=True).invoke({})
    assert state["orders"] and state["fills"] == []
    assert broker.state["cash"] == 10_000 and memory.cycles == 0

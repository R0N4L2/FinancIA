from pathlib import Path

from trading_agents import agents, graph
from trading_agents.broker import LocalPaperBroker
from trading_agents.config import Settings
from trading_agents.models import Order, ProposedOrder, RiskReview, TradeSignal


def make_settings(tmp_path: Path) -> Settings:
    return Settings(model="claude-opus-5-5", symbols=["AAPL", "MSFT"], max_position_pct=0.05,
                    max_daily_loss_pct=0.02, min_confidence=0.6, initial_cash=100_000,
                    state_file=tmp_path / "state.json", alpaca_key=None, alpaca_secret=None)


def portfolio(equity=100_000, start=100_000, cash=100_000, positions=None):
    return {"equity": equity, "start_of_day_equity": start, "cash": cash, "positions": positions or {}}


def buy(sym, pct=0.5):
    return ProposedOrder(symbol=sym, side="BUY", position_pct=pct, reason="test")


def sig(sym, action="BUY", conf=0.8):
    return TradeSignal(symbol=sym, action=action, confidence=conf, rationale="test")


def test_buy_capped_at_max_position(tmp_path):
    orders, rejected = agents.enforce_limits(
        make_settings(tmp_path), RiskReview(orders=[buy("AAPL", 0.5)], summary=""), [sig("AAPL")], portfolio())
    assert rejected == []
    assert orders[0].notional_usd == 5_000  # 5% de 100k, aunque el modelo pidió 50%


def test_rejects_low_confidence_unknown_symbol_and_sell_without_position(tmp_path):
    review = RiskReview(orders=[buy("AAPL"), buy("TSLA"),
                                ProposedOrder(symbol="MSFT", side="SELL", position_pct=0, reason="x")], summary="")
    orders, rejected = agents.enforce_limits(make_settings(tmp_path), review, [sig("AAPL", conf=0.3)], portfolio())
    assert orders == [] and len(rejected) == 3


def test_daily_loss_blocks_buys_but_allows_sells(tmp_path):
    review = RiskReview(orders=[buy("AAPL"), ProposedOrder(symbol="MSFT", side="SELL", position_pct=0, reason="x")],
                        summary="")
    pf = portfolio(equity=97_000, start=100_000, positions={"MSFT": {"qty": 1, "avg_price": 1, "market_value": 1}})
    orders, rejected = agents.enforce_limits(make_settings(tmp_path), review, [sig("AAPL")], pf)
    assert [o.side for o in orders] == ["SELL"] and "pérdida diaria" in rejected[0]


def test_local_broker_buy_then_sell(tmp_path):
    b = LocalPaperBroker(tmp_path / "s.json", 10_000)
    b.submit(Order(symbol="AAPL", side="BUY", notional_usd=1_000, reason="t"), price=100)
    assert b.portfolio({"AAPL": 110})["equity"] == 10_100
    b.submit(Order(symbol="AAPL", side="SELL", reason="t"), price=110)
    pf = LocalPaperBroker(tmp_path / "s.json", 10_000).portfolio({})  # el estado persiste en disco
    assert pf["positions"] == {} and pf["cash"] == 10_100


def test_full_graph_with_mocked_agents(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    monkeypatch.setattr(graph, "get_snapshot", lambda s: {"symbol": s, "last_close": 100.0})
    monkeypatch.setattr(agents, "analyst", lambda st, snaps: [sig("AAPL"), sig("MSFT", "HOLD")])
    monkeypatch.setattr(agents, "risk_manager", lambda st, s, p: RiskReview(orders=[buy("AAPL", 0.03)], summary="ok"))
    broker = LocalPaperBroker(settings.state_file, settings.initial_cash)

    state = graph.build_graph(settings, broker).invoke({})
    assert state["fills"][0]["symbol"] == "AAPL" and state["fills"][0]["notional"] == 3_000

"""Comité de Claude (capa lenta, cada 8h): reutiliza los agentes de FinancIA/trading/agents en modo dry-run.

Se ejecuta en dos pasos para no mezclar entornos:
    cd ~/FinancIA/trading/agents && uv run python ~/trader-ia/trader/committee_claude.py run > views.json
    cd ~/trader-ia && uv run python -m trader.committee_claude store < views.json
`run` lanza el grafo de agentes (técnico, noticias, debate, trader) sin ejecutar ni guardar órdenes y
emite su opinión por activo. `store` la guarda en model.committee_views (source='claude').
Voto: BUY -> +confianza, SELL -> -confianza, HOLD -> 0.
"""
import json
import os
import sys

SYMBOLS = "BTC/USDT,ETH/USDT,SOL/USDT,BNB/USDT,XRP/USDT"


def score(action: str, confidence: float) -> float:
    c = min(1.0, max(0.0, float(confidence)))
    return {"BUY": c, "SELL": -c}.get(action, 0.0)


def run() -> list[dict]:
    os.environ.setdefault("CRYPTO_SYMBOLS", SYMBOLS)
    from trading_agents.crypto.broker import CryptoPaperBroker
    from trading_agents.crypto.config import load_crypto_settings
    from trading_agents.crypto.graph import build_crypto_graph
    from trading_agents.crypto.memory import Memory

    s = load_crypto_settings()
    broker = CryptoPaperBroker(s.state_file, s.initial_cash, s.fee_pct, s.slippage_pct,
                               s.stop_loss_atr, s.take_profit_atr)
    state = build_crypto_graph(s, broker, Memory(s.memory_file), dry_run=True).invoke({})
    regime = state["technical"].market_regime if state.get("technical") else None
    return [{"symbol": d.symbol, "action": d.action, "confidence": score(d.action, d.confidence),
             "regime": regime, "rationale": d.rationale} for d in state["plan"].decisions]


def store(views: list[dict]) -> int:
    from .db import connect
    conn = connect()
    if conn is None:
        raise SystemExit("PostgreSQL no disponible")
    with conn:
        for v in views:
            conn.execute("INSERT INTO model.committee_views (symbol, action, confidence, regime, rationale, source) "
                         "VALUES (%s, %s, %s, %s, %s, 'claude')",
                         (v["symbol"], v["action"], v["confidence"], v.get("regime"), v.get("rationale")))
    return len(views)


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["run"]:
        print(json.dumps(run(), ensure_ascii=False))
    elif cmd == ["store"]:
        print(f"{store(json.load(sys.stdin))} opiniones guardadas")
    else:
        sys.exit(__doc__)

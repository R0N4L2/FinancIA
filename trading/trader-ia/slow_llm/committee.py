"""Comité local de la capa lenta: un LLM grande (AirLLM, en CPU) opina cada 8h sobre cada activo.

Hace UNA pasada del modelo por activo y lee las probabilidades de "Yes"/"No" en los logits
(no genera texto: con AirLLM en CPU cada pasada lee el modelo entero del disco).
El voto es P(yes) - P(no), acotado a (-1, 1] para no vetar, y se guarda en model.committee_views con source='airllm:<modelo>'.
Es un voto más para el consenso, nunca una orden.

Uso: uv run python committee.py ../models/Qwen3-8B [--symbols BTC/USDT,ETH/USDT]
"""
import argparse
import json
import os
import time
from pathlib import Path

import psycopg
import torch

DSN = os.getenv("TRADER_DB_DSN", "dbname=trader_ia")
SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"]
SYSTEM = ("You are a cautious crypto risk committee for a spot-only, long-only paper trading bot. "
          "Given the risk and market statistics of one asset, answer whether the next 24 hours look "
          "favorable to OPEN NEW LONG positions in it. Answer with a single word: Yes or No.")


def market_context(conn, symbol: str) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT vol_annual, var95_hist, cvar95_hist FROM risk.var_report(365) WHERE symbol = %s", (symbol,))
        vol, var95, cvar95 = cur.fetchone()
        cur.execute("SELECT close, vol30_annual, drawdown FROM risk.rolling_daily WHERE symbol = %s "
                    "ORDER BY ts DESC LIMIT 1", (symbol,))
        close, vol30, dd = cur.fetchone()
        cur.execute("SELECT close FROM market.ohlcv WHERE symbol = %s AND timeframe = '1d' ORDER BY ts DESC LIMIT 31",
                    (symbol,))
        closes = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT corr FROM risk.correlations(90) WHERE (symbol_a, symbol_b) IN ((%s, 'BTC/USDT'), "
                    "('BTC/USDT', %s))", (symbol, symbol))
        corr = cur.fetchone()
    pct = lambda n: round((closes[0] / closes[n] - 1) * 100, 2) if len(closes) > n else None  # noqa: E731
    return {"asset": symbol, "return_1d_pct": pct(1), "return_7d_pct": pct(7), "return_30d_pct": pct(30),
            "volatility_30d_annual_pct": round(vol30 * 100, 1), "volatility_1y_annual_pct": round(vol * 100, 1),
            "drawdown_from_peak_pct": round(dd * 100, 1), "var95_1d_pct": round(var95 * 100, 2),
            "cvar95_1d_pct": round(cvar95 * 100, 2), "corr_with_btc_90d": round(corr[0], 2) if corr else 1.0}


def yes_no_score(model, tokenizer, context: dict) -> float:
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": json.dumps(context)}]
    text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    ids = tokenizer(text, return_tensors="pt").input_ids
    with torch.no_grad():
        logits = model(input_ids=ids).logits[0, -1].float()
    yes, no = (tokenizer.encode(w, add_special_tokens=False)[0] for w in ("Yes", "No"))
    p_yes, p_no = torch.softmax(logits[[yes, no]], dim=0).tolist()
    return max(-0.999, p_yes - p_no)  # -1 exacto es un veto: el comité local opina, no veta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model_path")
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    args = ap.parse_args()

    from airllm import AutoModel
    from transformers import AutoTokenizer
    path = str(Path(args.model_path).resolve())
    tokenizer = AutoTokenizer.from_pretrained(path)
    model = AutoModel.from_pretrained(path, device="cpu", max_seq_len=1024, prefetching=False)
    source = f"airllm:{Path(path).name}"

    with psycopg.connect(DSN) as conn:
        for sym in args.symbols.split(","):
            ctx = market_context(conn, sym)
            t0 = time.perf_counter()
            score = yes_no_score(model, tokenizer, ctx)
            secs = time.perf_counter() - t0
            action = "BUY" if score > 0.2 else "AVOID" if score < -0.2 else "NEUTRAL"
            conn.execute("INSERT INTO model.committee_views (symbol, action, confidence, rationale, source) "
                         "VALUES (%s, %s, %s, %s, %s)",
                         (sym, action, score, json.dumps({"context": ctx, "seconds": round(secs, 1)}), source))
            conn.commit()
            print(f"{sym}: {action} score={score:+.2f} ({secs:.0f}s)", flush=True)


if __name__ == "__main__":
    main()

"""Benchmark de clasificadores de sentimiento (FinBERT, CryptoBERT) sobre titulares etiquetados a mano.

No deciden operaciones: aportan el sentimiento de las noticias como un voto más.
Usa transformers, que está en el entorno de ~/trading-agents:
    ~/trading-agents/.venv/bin/python trader/bench/classifiers.py models/finbert
"""
import json
import resource
import sys
import time

HEADLINES = [  # (titular, sentimiento esperado: 1 positivo, 0 neutral, -1 negativo)
    ("SEC approves spot Ethereum ETF applications from major asset managers", 1),
    ("Bitcoin hits new all-time high as institutional inflows accelerate", 1),
    ("BlackRock bitcoin fund records largest daily inflow since launch", 1),
    ("Solana network upgrade cuts fees and boosts throughput", 1),
    ("Major bank launches crypto custody service for clients", 1),
    ("Ripple wins key court ruling against regulator", 1),
    ("Exchange hacked, $200 million in user funds stolen", -1),
    ("Regulators sue major crypto exchange for securities violations", -1),
    ("Bitcoin plunges 12% as leveraged long positions are liquidated", -1),
    ("Stablecoin loses its dollar peg amid bank run", -1),
    ("Country bans cryptocurrency mining and trading", -1),
    ("DeFi protocol exploited through smart contract bug, losses mount", -1),
    ("Fed signals more rate hikes, risk assets tumble", -1),
    ("Crypto lender files for bankruptcy and freezes withdrawals", -1),
    ("Bitcoin trades flat ahead of the weekly options expiry", 0),
    ("Ethereum developers schedule next network call for Thursday", 0),
    ("Exchange lists new trading pairs for existing tokens", 0),
    ("Analysts publish quarterly report on blockchain activity", 0),
]
LABELS = {"positive": 1, "bullish": 1, "neutral": 0, "negative": -1, "bearish": -1}


def main(model_path: str) -> dict:
    from transformers import pipeline
    clf = pipeline("text-classification", model=model_path, tokenizer=model_path, device=-1, truncation=True)
    hits, lat = 0, []
    for text, expected in HEADLINES:
        t0 = time.perf_counter()
        label = clf(text)[0]["label"].lower()
        lat.append((time.perf_counter() - t0) * 1000)
        hits += LABELS.get(label, 0) == expected
    lat.sort()
    return {"model": model_path.rstrip("/").split("/")[-1], "kind": "sentiment", "n": len(HEADLINES),
            "accuracy": round(hits / len(HEADLINES), 3), "latency_p50_ms": round(lat[len(lat) // 2], 1),
            "latency_p95_ms": round(lat[int(len(lat) * 0.95) - 1], 1),
            "peak_ram_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)}


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1])))

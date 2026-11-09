"""Calibración honesta del umbral de un filtro: se elige con las señales de desarrollo y se evalúa con las
reservadas (2026), que no se usan para elegir nada.

El score de cada señal es el voto del filtro en [-1, 1] (detalle guardado por trader.bench.run).
Se busca el umbral que maximiza la media por operación en desarrollo con un mínimo de operaciones; solo vale
si supera a la base (todas las señales). Si ninguno la supera, el filtro no aporta y se descarta.

Uso: uv run python -m trader.bench.calibrate user_data/bench/detail_jevify_127.0.0.1:8600.jsonl
"""
import json
import sys
from pathlib import Path

import numpy as np

CUT = "2026-01-01"


def split_by_date(rows: list[dict], cut: str = CUT) -> tuple[list[dict], list[dict]]:
    return [r for r in rows if r["signal_ts"] < cut], [r for r in rows if r["signal_ts"] >= cut]


def _mean(rows: list[dict]) -> float:
    return float(np.mean([r["profit_ratio"] for r in rows])) if rows else float("nan")


def choose_threshold(dev: list[dict], min_trades: int = 20) -> float | None:
    base = _mean(dev)
    best, best_mean = None, base
    for t in sorted({r["score"] for r in dev}):
        kept = [r for r in dev if r["score"] >= t]
        if len(kept) < min_trades:
            break
        m = _mean(kept)
        if m > best_mean + 1e-9:  # mejora real, no ruido de coma flotante
            best, best_mean = t, m
    return best


def evaluate(rows: list[dict], threshold: float) -> dict:
    kept = [r for r in rows if r["score"] >= threshold]
    return {
        "n": len(rows), "allowed": len(kept),
        "base_mean_pct": round(_mean(rows) * 100, 4),
        "filtered_mean_pct": round(_mean(kept) * 100, 4) if kept else None,
        "filtered_win_rate_pct": round(sum(r["profit_ratio"] > 0 for r in kept) / len(kept) * 100, 1) if kept else None,
    }


def main(path: str) -> dict:
    rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line]
    rows = [r for r in rows if r.get("score") is not None]
    dev, test = split_by_date(rows)
    t = choose_threshold(dev)
    result = {"detail": Path(path).name, "dev_signals": len(dev), "test_signals": len(test), "threshold": t}
    if t is not None:
        result["dev"] = evaluate(dev, t)
        result["test_2026"] = evaluate(test, t)
    return result


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(json.dumps(main(sys.argv[1]), indent=2))

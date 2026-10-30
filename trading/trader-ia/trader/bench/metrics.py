"""Métricas del benchmark: ¿un filtro de IA añade valor a las señales de la estrategia base?"""
import json
import math
import re

import numpy as np

_JSON = re.compile(r"\{[^{}]*\}")


def parse_decision(text: str) -> tuple[bool, float] | None:
    """Extrae {"allow": bool, "confidence": float} de la respuesta. Si no es válida, None (= no operar)."""
    for chunk in reversed(_JSON.findall(text or "")):
        try:
            d = json.loads(chunk)
        except ValueError:
            continue
        conf = d.get("confidence")
        if (isinstance(d.get("allow"), bool) and isinstance(conf, (int, float)) and not isinstance(conf, bool)
                and math.isfinite(conf)):
            return d["allow"], min(1.0, max(0.0, float(conf)))
    return None


def filter_report(profits: list[float], allowed: list[bool | None], latencies_ms: list[float | None],
                  peak_ram_mb: float) -> dict:
    p = np.asarray(profits, dtype=float)
    ok = np.array([a is True for a in allowed])
    lat = np.array([x for x in latencies_ms if x is not None], dtype=float)
    kept = p[ok]
    return {
        "n": len(p), "allowed": int(ok.sum()), "failures": sum(a is None for a in allowed),
        "base_win_rate": float((p > 0).mean()),
        "filtered_win_rate": float((kept > 0).mean()) if kept.size else 0.0,
        "base_profit_sum": float(p.sum()),
        "filtered_profit_sum": float(kept.sum()),
        "latency_p50_ms": float(np.percentile(lat, 50)) if lat.size else None,
        "latency_p95_ms": float(np.percentile(lat, 95)) if lat.size else None,
        "peak_ram_mb": peak_ram_mb,
    }

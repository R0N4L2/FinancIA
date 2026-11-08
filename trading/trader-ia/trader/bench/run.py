"""Benchmark de filtros de IA sobre las señales etiquetadas (user_data/bench/signals.jsonl).

Cada modelo ve las variables de una señal de compra y responde si la dejaría pasar. Se mide:
latencia, RAM máxima del proceso y si las señales que deja pasar son mejores que todas.

Uso (un modelo por proceso, para que la RAM medida sea solo la suya):
    uv run python -m trader.bench.run gguf  models/Qwen3-0.6B-Q4_K_M.gguf
    uv run python -m trader.bench.run claude claude-haiku-5-5
    uv run python -m trader.bench.run jevify http://127.0.0.1:8600   # jevify serve <receta> --port 8600
    uv run python -m trader.bench.run memory pgvector                # casos parecidos (memory.cases)
"""
import json
import math
import os
import resource
import sys
import time
from pathlib import Path

from ..db import ROOT
from .metrics import filter_report, parse_decision

SIGNALS = ROOT / "user_data" / "bench" / "signals.jsonl"
RESULTS = ROOT / "user_data" / "bench" / "results.jsonl"
TIMEOUT_S = 30.0  # igual que el bot con IA (FILTER_TIMEOUT_S): pasado este tiempo la operación no se abre

SYSTEM = ("Eres un filtro de riesgo para compras spot de criptomonedas en velas de 1h. Recibes una señal de "
          "compra de una estrategia de cruce de medias y sus indicadores. Decide si dejarla pasar. "
          "La mayoría de estas señales pierden dinero: deja pasar solo las que tengan contexto favorable. "
          'Responde SOLO con JSON: {"allow": true|false, "confidence": 0.0-1.0}')


def prompt(sig: dict) -> str:
    return json.dumps({"pair": sig["pair"], "indicators": sig["features"], "btc_context": sig["btc"]})


def gguf_backend(path: str):
    from llama_cpp import Llama
    llm = Llama(model_path=path, n_ctx=1024, n_threads=max(1, (os.cpu_count() or 2) - 1), verbose=False)

    def ask(sig: dict) -> str:
        out = llm.create_chat_completion(
            messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt(sig) + " /no_think"}],
            temperature=0, max_tokens=64)
        return out["choices"][0]["message"]["content"]
    return ask


def claude_backend(model: str):
    import anthropic
    client = anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=0)

    def ask(sig: dict) -> str:
        msg = client.messages.create(model=model, max_tokens=64, system=SYSTEM,
                                     messages=[{"role": "user", "content": prompt(sig)}])
        return "".join(b.text for b in msg.content if b.type == "text")
    return ask


JEVIFY_QUESTION = ("Given these indicators and the BTC context, is this buy signal likely to be profitable "
                   "after fees over the next day?")


def noul_to_decision(p_true) -> str:
    """Probabilidad de 'sí' (jevify) -> la misma respuesta JSON que dan los demás backends."""
    if not (isinstance(p_true, (int, float)) and not isinstance(p_true, bool) and math.isfinite(p_true)
            and 0.0 <= p_true <= 1.0):
        return ""
    return json.dumps({"allow": p_true > 0.5, "confidence": round(abs(2 * p_true - 1), 6)})


def jevify_backend(url: str):
    import httpx
    client = httpx.Client(base_url=url.rstrip("/"), timeout=TIMEOUT_S)
    model = client.get("/v1/models").json()["models"][0]["name"]  # formato de la API de Jev

    def ask(sig: dict) -> str:
        r = client.post("/v1/systemone", json={
            "model": model, "state": prompt(sig),
            "questions": {"take": {"type": "noul", "instructions": JEVIFY_QUESTION}}})
        r.raise_for_status()
        return noul_to_decision(r.json()["answers"]["take"]["noul"])
    return ask


def vote_to_decision(vote) -> str:
    """Un voto del consenso -> la misma respuesta JSON que dan los demás backends."""
    if vote is None:
        return ""
    return json.dumps({"allow": vote.score > 0, "confidence": round(abs(vote.score), 6)})


def memory_backend(_target: str):
    import pandas as pd

    from ..db import connect
    from ..memory.cases import case_vote
    conn = connect()

    def ask(sig: dict) -> str:
        return vote_to_decision(case_vote(conn, sig, pd.Timestamp(sig["signal_ts"])))
    return ask


def peak_ram_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # Linux: KB


def run(kind: str, target: str) -> dict:
    signals = [json.loads(line) for line in SIGNALS.read_text().splitlines() if line]
    ask = {"gguf": gguf_backend, "claude": claude_backend, "jevify": jevify_backend,
           "memory": memory_backend}[kind](target)
    allowed, latencies, detail = [], [], []
    for sig in signals:
        t0 = time.perf_counter()
        try:
            decision = parse_decision(ask(sig))
        except Exception:
            decision = None
        ms = (time.perf_counter() - t0) * 1000
        if ms > TIMEOUT_S * 1000:
            decision = None  # demasiado lento = no se opera
        allowed.append(decision[0] if decision else None)
        latencies.append(ms)
        detail.append({"signal_ts": sig["signal_ts"], "pair": sig["pair"], "profit_ratio": sig["profit_ratio"],
                       "score": (decision[1] if decision[0] else -decision[1]) if decision else None,
                       "ms": round(ms)})
    (RESULTS.parent / f"detail_{kind}_{Path(target).name}.jsonl").write_text(
        "\n".join(json.dumps(d) for d in detail) + "\n")  # voto por señal, para calibrar (trader.bench.calibrate)
    report = {"model": Path(target).name, "kind": kind,
              **filter_report([s["profit_ratio"] for s in signals], allowed, latencies, round(peak_ram_mb()))}
    with RESULTS.open("a") as f:
        f.write(json.dumps(report) + "\n")
    return report


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(json.dumps(run(sys.argv[1], sys.argv[2]), indent=2))

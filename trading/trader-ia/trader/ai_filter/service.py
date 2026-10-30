"""Servicio del filtro local de IA: carga el modelo una vez y responde POST /decide con la señal.

Corre como servicio aparte (systemd con MemoryMax=2500M), así el límite de RAM se aplica al modelo
y un fallo suyo nunca tumba al bot. Solo escucha en 127.0.0.1.

Uso: uv run python -m trader.ai_filter.service models/Qwen3-1.7B-Q4_K_M.gguf [--port 8765]
"""
import argparse
import json
import resource
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from typing import Callable

from ..bench.metrics import parse_decision
from ..bench.run import gguf_backend

MAX_BODY = 16_384


def make_server(backend: Callable[[dict], str], model_name: str, port: int = 8765) -> ThreadingHTTPServer:
    lock = Lock()  # un modelo, una inferencia a la vez

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # sin ruido en el log por cada petición
            pass

        def _reply(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/health":
                self._reply(200, {"model": model_name,
                                  "ram_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)})
            else:
                self._reply(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/decide":
                return self._reply(404, {"error": "not found"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 < length <= MAX_BODY:
                    raise ValueError("tamaño")
                signal = json.loads(self.rfile.read(length))
                if not isinstance(signal, dict) or not isinstance(signal.get("features"), dict):
                    raise ValueError("forma")
            except ValueError:
                return self._reply(400, {"error": "señal inválida"})
            t0 = time.perf_counter()
            try:
                with lock:
                    decision = parse_decision(backend(signal))
            except Exception as e:
                return self._reply(500, {"error": type(e).__name__})
            ms = round((time.perf_counter() - t0) * 1000)
            if decision is None:
                return self._reply(422, {"error": "respuesta del modelo no válida", "latency_ms": ms})
            self._reply(200, {"allow": decision[0], "confidence": decision[1], "latency_ms": ms, "model": model_name})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("model_path")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    srv = make_server(gguf_backend(args.model_path), Path(args.model_path).stem, args.port)
    print(f"Filtro IA escuchando en 127.0.0.1:{args.port}", flush=True)
    srv.serve_forever()

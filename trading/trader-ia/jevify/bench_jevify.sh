#!/usr/bin/env bash
# Benchmark de Qwen3-1.7B leído con jevify (una pasada, probabilidad de sí/no desde los logits).
# El servidor de llama-cpp-python corre en un scope de systemd con MemoryMax=2500M (límite del plan).
set -euo pipefail
cd "$(dirname "$0")/.."
RECIPE=jevify/qwen3-1.7b.llamacpp-python.yaml
UNIT=trader-jevify-llm-bench

cleanup() { systemctl --user stop "$UNIT" 2>/dev/null || true; kill "${JEV_PID:-0}" 2>/dev/null || true; }
trap cleanup EXIT

systemd-run --user --unit "$UNIT" -p MemoryMax=2500M -p MemorySwapMax=0 --working-directory "$PWD" \
  .venv/bin/python -m llama_cpp.server --model models/Qwen3-1.7B-Q4_K_M.gguf \
  --host 127.0.0.1 --port 8090 --n_ctx 2048 --n_threads 3
for _ in $(seq 60); do curl -sf http://127.0.0.1:8090/v1/models >/dev/null && break; sleep 2; done

echo "== probe"; .venv/bin/jevify probe "$RECIPE" 2>&1 | tail -20
.venv/bin/jevify serve "$RECIPE" --port 8600 > user_data/logs/jevify_serve.log 2>&1 &
JEV_PID=$!
for _ in $(seq 30); do curl -sf http://127.0.0.1:8600/health >/dev/null && break; sleep 1; done

echo "== bench"; .venv/bin/python -m trader.bench.run jevify http://127.0.0.1:8600
CG=$(systemctl --user show -p ControlGroup --value "$UNIT")
echo "== RAM máxima del servidor (MB): $(( $(cat /sys/fs/cgroup${CG}/memory.peak) / 1048576 ))"

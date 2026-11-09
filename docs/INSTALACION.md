# Instalación (Linux)

Probado en Ubuntu 24.04 con 7 GB de RAM y 4 núcleos, sin GPU. Todo corre en local.

## 1. Requisitos del sistema

```bash
sudo apt install -y postgresql postgresql-contrib postgresql-16-pgvector git build-essential
curl -LsSf https://astral.sh/uv/install.sh | sh        # gestor de Python (uv)
sudo -u postgres createuser --createdb "$USER"         # tu usuario en PostgreSQL, sin contraseña (socket local)
createdb trader_ia
sudo -u postgres psql -d trader_ia -c "CREATE EXTENSION IF NOT EXISTS vector"   # pgvector (memoria de casos)
```

## 2. Código

```bash
git clone https://github.com/R0N4L2/FinancIA.git ~/FinancIA
cd ~/FinancIA
```

## 3. FinancIA (raíz)

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt
cp .env.example .env                                   # ANTHROPIC_API_KEY: la escribes tú
.venv/bin/python scripts/backfill_historical.py        # 10 años de histórico -> esquema financia
.venv/bin/python -m pytest
```

## 4. trader-ia

```bash
cd ~/FinancIA/trading/trader-ia
uv sync                                                # incluye Freqtrade, FreqAI, llama-cpp-python (compila ~10 min)
psql -d trader_ia -f db/schema.sql
uv run freqtrade download-data --userdir user_data -c user_data/config.json \
    --timeframes 1h 4h 1d --timerange 20230101-
uv run python db/load_ohlcv.py                         # velas de Freqtrade -> market.ohlcv
uv run python -m trader.bridges.history                # histórico de FinancIA -> market.ohlcv
uv run python -m trader.jobs risk                      # GARCH, VaR Monte Carlo, pesos de cartera
uv run python -m trader.memory.cases build             # memoria de casos parecidos (pgvector)
uv run pytest
ln -s ~/FinancIA/trading/trader-ia ~/trader-ia         # las unidades de systemd usan esta ruta
```

## 5. Comité de la capa lenta

```bash
cd ~/FinancIA/trading/agents && uv sync && cp .env.example .env   # ANTHROPIC_API_KEY aquí también
cd ~/FinancIA/trading/trader-ia/slow_llm && uv sync               # AirLLM + PyTorch CPU (entorno aparte)
```

## 6. Modelos de IA locales (opcional, no se versionan)

Se descargan en `trading/trader-ia/models/`. Los candidatos, su tamaño y por qué se eligió cada uno están en
[`DECISIONES.md`](../trading/trader-ia/DECISIONES.md).

```bash
cd ~/FinancIA/trading/trader-ia/models
curl -LO https://huggingface.co/unsloth/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q4_K_M.gguf   # 1,1 GB
cd .. && uv run hf download Qwen/Qwen3-8B --local-dir models/Qwen3-8B                          # 16,4 GB (AirLLM)
```

## 7. Servicios 24/7

**Bots y tareas de datos y riesgo, en Docker:**

```bash
sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker "$USER"                       # y volver a iniciar sesión
cd ~/FinancIA/trading/trader-ia
docker compose build                                  # imagen oficial de Freqtrade 2026.9 (FreqAI) + dependencias
docker compose up -d bot-baseline scheduler
```

**Comité y corrida diaria de FinancIA, en systemd:**

```bash
cp ~/FinancIA/trading/trader-ia/deploy/systemd/{trader-committee,financia-daily}.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now trader-committee.timer financia-daily.timer
sudo loginctl enable-linger "$USER"                   # que sigan corriendo sin sesión abierta
```

El bot con IA se arranca cuando hay un filtro elegido (ver `DECISIONES.md`):

```bash
docker compose --profile ai up -d bot-ai
```

Sin Docker, `deploy/systemd/` también tiene unidades para los bots (`trader-baseline`, `trader-ai`) y los timers
de datos y riesgo (`trader-data`, `trader-risk`). **No arranques el mismo bot en los dos sitios a la vez**: los dos
escribirían en el mismo esquema de la base.

Siguiente: [Operación](OPERACION.md).

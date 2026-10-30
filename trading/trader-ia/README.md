# trader-ia

Trading de criptomonedas **solo en simulación** (Freqtrade dry-run). No hay ningún camino a dinero real.
Arquitectura general: [../../docs/ARQUITECTURA.md](../../docs/ARQUITECTURA.md) · Decisiones: [DECISIONES.md](DECISIONES.md).

## Puesta en marcha

```bash
uv sync
createdb trader_ia && psql -d trader_ia -f db/schema.sql
uv run freqtrade download-data --userdir user_data -c user_data/config.json --timeframes 1h 4h 1d --timerange 20230101-
uv run python db/load_ohlcv.py          # velas -> PostgreSQL
uv run python -m trader.jobs risk       # GARCH, VaR Monte Carlo, pesos HRP / mínima varianza
uv run pytest
```

## Servicios 24/7

**Recomendado: Docker** (`compose.yaml`) para los bots y el planificador; ver [Instalación](../../docs/INSTALACION.md#7-servicios-247).

```bash
docker compose build && docker compose up -d bot-baseline scheduler
```

**Alternativa: systemd de usuario**

Las unidades de `deploy/systemd/` asumen el proyecto en `~/trader-ia`; ajusta `WorkingDirectory` si está en otro sitio.

```bash
cp deploy/systemd/* ~/.config/systemd/user/ && systemctl --user daemon-reload
systemctl --user enable --now trader-baseline.service trader-data.timer trader-risk.timer
sudo loginctl enable-linger "$USER"     # que sigan corriendo sin sesión abierta
```

| Unidad | Qué hace |
|---|---|
| `trader-baseline` | Bot sin IA (esquema `bot_baseline`) |
| `trader-ai` + `trader-ai-filter` | Bot con IA (esquema `bot_ai`) y su filtro local, con `MemoryMax=2500M` |
| `trader-data.timer` | Velas nuevas cada hora |
| `trader-risk.timer` | Riesgo y cartera cada día |
| `trader-committee.timer` | Comité cada 8h: Claude (necesita `ANTHROPIC_API_KEY` en `trading/agents/.env`) y LLM local con AirLLM |

El filtro lee el modelo de `ai_filter.env` (no versionado): `AI_FILTER_MODEL=models/<modelo>.gguf`.

## Modelos de IA

No se versionan (`models/`, varios GB). Candidatos y resultados del benchmark en `DECISIONES.md`:

```bash
uv run python -m trader.bench.run gguf models/Qwen3-1.7B-Q4_K_M.gguf
```

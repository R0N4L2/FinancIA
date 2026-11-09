# Operación

## Servicios

Los bots y las tareas que los alimentan corren en **Docker** (`trading/trader-ia/compose.yaml`); el comité y la
corrida diaria de FinancIA siguen en **systemd** (tienen dependencias pesadas: PyTorch, Prophet).

| Servicio | Dónde | Cuándo | Qué hace |
|---|---|---|---|
| `bot-baseline` | Docker | siempre | Bot **sin IA** en dry-run (esquema `bot_baseline`), `mem_limit 1500m` |
| `bot-ai` | Docker (perfil `ai`) | siempre | Bot **con IA** (esquema `bot_ai`): filtro de memoria de casos, desde el 2026-11-08 |
| `scheduler` | Docker | cada hora :03 UTC | Velas de Binance + histórico de FinancIA → `market.ohlcv`, memoria de casos (`memory.cases`) |
| | | cada día 00:20 UTC | GARCH, VaR Monte Carlo y pesos de cartera |
| | | domingos 23:30 UTC | Informe semanal del A/B → `user_data/reports/semana_<fecha>.md` |
| `trader-committee.timer` | systemd | 00:30, 08:30, 16:30 UTC | Comité: Claude, sentimiento de FinancIA, AirLLM |
| `financia-daily.timer` | systemd | cada día 00:05 UTC | Backfill, KPIs, predicciones a 7 días y su evaluación |

```bash
cd ~/trader-ia
docker compose ps                                  # estado de los contenedores
docker compose logs -f bot-baseline                # log en vivo de un bot
tail -f user_data/logs/bot_baseline.log            # el mismo log, en el volumen compartido
docker compose restart bot-baseline                # tras cambiar la estrategia (el código se monta, no hay que reconstruir)
docker compose build && docker compose up -d       # tras cambiar dependencias (docker/bot.Dockerfile)
systemctl --user list-timers | grep -E "trader|financia"   # comité y FinancIA
journalctl --user -u trader-committee -n 50
```

Los contenedores usan PostgreSQL del host por el socket local (`/var/run/postgresql`) con el usuario del sistema
(uid 1000), sin contraseñas, y vuelven a arrancar solos tras un reinicio (`restart: unless-stopped`).

## Ver resultados

- **Desde el agente de FinancIA**: pregúntale por el trading; usa `get_trading_status` (solo lectura).
- **Desde SQL**: consultas listas en [Base de datos](BASE_DE_DATOS.md#consultas-útiles).
- **Informe semanal**: `user_data/reports/semana_<fecha>.md` (o a mano: `uv run python -m trader.report`). Incluye la
  evaluación en sombra de cada decisión del bot con IA.
- **Dashboard local** (FinancIA): `cd ~/FinancIA && .venv/bin/streamlit run dashboard.py` → http://localhost:8501

## Comparación A/B (sin IA vs con IA)

- Duración mínima: **4 semanas** desde que arrancan los dos bots, en dry-run 24/7.
- Se comparan resultado, profit factor, caída máxima y número de operaciones.
- **Regla fijada antes de empezar:** si el bot con IA no mejora al bot sin IA en resultado **y** caída máxima,
  el filtro se desactiva y se registra en `trading/trader-ia/DECISIONES.md`.
- Cada fuente de voto se evalúa por separado con `model.ai_decisions` (todos los votos quedan en `reason`).

## Backtest

```bash
cd ~/trader-ia
uv run freqtrade backtesting --userdir user_data -c user_data/config.json -s BaselineTrend \
    --timerange 20260101-20261028 --fee 0.001 --export none
```

El periodo 2026 está **reservado**: no se ajustan parámetros mirándolo (sería sobreajuste).

## Benchmark de filtros locales

```bash
cd ~/trader-ia
uv run python -m trader.bench.run gguf models/Qwen3-1.7B-Q4_K_M.gguf     # el modelo genera la respuesta
jevify/bench_jevify.sh                                                   # sí/no leído de los logits (jevify)
```

Cada ejecución añade una línea a `user_data/bench/results.jsonl` (latencia p50/p95, RAM, acierto).

## Problemas frecuentes

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| El bot no compra nunca | VaR o pesos con más de 48h (el riesgo bloquea) | `docker compose logs scheduler` y, si hace falta, `docker compose exec scheduler python -m trader.jobs risk` |
| `Riesgo bloquea …: exposición` en el log | Ya hay ~30% del capital invertido | Normal: es el límite |
| `IA …: falta voto obligatorio: local_filter` | Filtro caído o más lento de 30 s | `systemctl --user status trader-ai-filter` |
| El comité no deja votos de Claude | `ANTHROPIC_API_KEY` vacía en `trading/agents/.env` | Escribir la clave (a mano, nunca en git) |
| `PostgreSQL no disponible` | Servicio parado, o el contenedor no ve el socket | `sudo systemctl start postgresql`; comprobar el volumen `/var/run/postgresql` en `compose.yaml` |
| `permission denied` al usar `docker` | Tu usuario no está en el grupo `docker` | `sudo usermod -aG docker $USER` y volver a iniciar sesión |

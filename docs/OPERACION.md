# Operación

## Servicios

| Unidad (systemd de usuario) | Cuándo | Qué hace |
|---|---|---|
| `trader-baseline` | siempre | Bot **sin IA** en dry-run (esquema `bot_baseline`) |
| `trader-ai` + `trader-ai-filter` | siempre | Bot **con IA** y su filtro local (`MemoryMax=2500M`) |
| `trader-data.timer` | cada hora (:03) | Velas nuevas de Binance + histórico de FinancIA → `market.ohlcv`, y reconstruye la memoria de casos (`memory.cases`) |
| `trader-risk.timer` | cada día 00:20 UTC | GARCH, VaR Monte Carlo y pesos de cartera |
| `trader-committee.timer` | 00:30, 08:30, 16:30 UTC | Comité: Claude, sentimiento de FinancIA, AirLLM |
| `financia-daily.timer` | cada día 00:05 UTC | Backfill, KPIs, predicciones a 7 días y su evaluación |

```bash
systemctl --user list-timers | grep -E "trader|financia"     # próximas ejecuciones
systemctl --user status trader-baseline                       # estado de un servicio
journalctl --user -u trader-committee -n 50                   # log de la última ejecución
tail -f ~/trader-ia/user_data/logs/bot_baseline.log           # log en vivo de un bot
systemctl --user restart trader-baseline                      # tras cambiar la estrategia
```

## Ver resultados

- **Desde el agente de FinancIA**: pregúntale por el trading; usa `get_trading_status` (solo lectura).
- **Desde SQL**: consultas listas en [Base de datos](BASE_DE_DATOS.md#consultas-útiles).
- **Dashboard local**: `streamlit run dashboard.py` (FinancIA).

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
| El bot no compra nunca | VaR o pesos con más de 48h (el riesgo bloquea) | `systemctl --user start trader-risk` y revisar su log |
| `Riesgo bloquea …: exposición` en el log | Ya hay ~30% del capital invertido | Normal: es el límite |
| `IA …: falta voto obligatorio: local_filter` | Filtro caído o más lento de 10 s | `systemctl --user status trader-ai-filter` |
| El comité no deja votos de Claude | `ANTHROPIC_API_KEY` vacía en `trading/agents/.env` | Escribir la clave (a mano, nunca en git) |
| `PostgreSQL no disponible` | Servicio parado | `sudo systemctl start postgresql` |

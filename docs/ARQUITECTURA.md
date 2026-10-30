# Arquitectura de FinancIA + trading

FinancIA analiza; `trading/` simula la ejecución con riesgo controlado. **Nada opera con dinero real**:
todo el trading es paper o dry-run, y el paso a real solo lo puede dar el dueño del proyecto a mano.

```
                 ┌──────────────── FinancIA (raíz) ────────────────┐
                 │ agente Claude (17 herramientas) · noticias      │
                 │ SQLite 10 años · predicciones · KPIs (Gold)     │
                 │ Supabase  ──►  dashboard Next.js (Vercel)       │
                 └──────▲─────────────────────────┬────────────────┘
   trader.bridges.supabase                         │ trader.bridges.history
   (riesgo, operaciones, decisiones IA)            ▼ (velas diarias de 10 años)
┌──────────────────────── trading/trader-ia (PostgreSQL local) ────────────────────────┐
│ Datos      market.ohlcv · funding · fear&greed          (cada hora, systemd)        │
│ Lento 4h   comité: Claude (trading/agents) + LLM local con AirLLM ──► committee_views│
│ Medio      predictor LightGBM (FreqAI), GARCH(1,1)-t, VaR Monte Carlo, HRP           │
│ Rápido     filtro local (≤2,5 GB RAM, ≤10 s) ──► consenso ponderado con veto        │
│ Riesgo     reglas fijas sin IA: exposición, pérdida diaria, VaR, deslizamiento       │
│ Ejecución  Freqtrade dry-run: bot_baseline (sin IA) vs bot_ai (A/B, ≥4 semanas)     │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

## Piezas

| Carpeta | Qué es | Entorno |
|---|---|---|
| raíz | FinancIA: agente de análisis, histórico, KPIs, dashboard | `requirements.txt` |
| `trading/agents` | Agentes LangGraph de acciones y cripto (técnico, noticias, debate alcista/bajista, trader, riesgo, reflexión). En trader-ia actúa como comité de la capa lenta | `uv` |
| `trading/trader-ia` | Freqtrade + PostgreSQL + modelos de riesgo y cartera + filtro y consenso de IA | `uv` |
| `trading/trader-ia/slow_llm` | LLM grande en CPU con AirLLM (entorno aparte por PyTorch) | `uv` |

## Principios

1. **La IA nunca construye órdenes.** Los modelos emiten votos en [-1, 1]; el consenso (`trader/consensus.py`)
   los agrega y la capa de riesgo determinista (`trader/risk_gate.py`) tiene la última palabra.
2. **Fallo = no operar.** Si el filtro local falla, tarda más de 10 s o responde algo inválido, no se compra.
3. **Medir antes de creer.** Cada capa se compara contra la estrategia base sin IA; si no mejora, se desactiva
   y queda registrado en `trading/trader-ia/DECISIONES.md`.
4. **Sin mirar al futuro.** En backtest no se usan el VaR ni el comité de hoy.

## Puentes

```bash
cd trading/trader-ia
uv run python -m trader.bridges.history     # SQLite de FinancIA -> market.ohlcv (no pisa velas existentes)
uv run python -m trader.bridges.supabase    # riesgo + operaciones + decisiones -> Supabase (tablas trading_*)
```

`SUPABASE_DB_URL` es una credencial de escritura: solo como variable de entorno, nunca en archivos del repo.
Las tablas `trading_*` tienen RLS con lectura pública y sin políticas de escritura, igual que las de FinancIA.

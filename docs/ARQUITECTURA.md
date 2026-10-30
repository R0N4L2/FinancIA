# Arquitectura de FinancIA + trading

FinancIA analiza; `trading/` simula la ejecución con riesgo controlado. **Nada opera con dinero real**:
todo el trading es paper o dry-run, y el paso a real solo lo puede dar el dueño del proyecto a mano.
Todo vive en **un solo PostgreSQL local** (base `trader_ia`), sin servicios en la nube.

```
┌───────────────────────────── FinancIA (raíz) ─────────────────────────────┐
│ agente Claude (18 herramientas) · noticias · sentimiento · KPIs · Streamlit│
│ predictor ML a 7 días · histórico de 10 años                               │
│        ▲ get_trading_status (solo lectura)          │ escribe               │
└────────┼────────────────────────────────────────────┼──────────────────────┘
         │                                            ▼
┌────────┴──────────────── PostgreSQL local · base trader_ia ─────────────────┐
│ financia.*   ohlcv (10 años) · predictions · kpis                           │
│ market.*     ohlcv (Freqtrade + histórico de FinancIA) · funding · F&G      │
│ model.*      predicciones · comité · decisiones de IA · runs                │
│ risk.*       VaR/CVaR en SQL · volatilidad · drawdown · VaR Monte Carlo     │
│ portfolio.*  pesos HRP / inverso de volatilidad / mínima varianza           │
│ bot_baseline.* · bot_ai.*   operaciones de cada bot (Freqtrade)             │
└────────▲────────────────────────────────────────────────────────────────────┘
         │ lee y escribe
┌────────┴──────────────────────── trading/trader-ia ─────────────────────────┐
│ Lento 4h   comité: Claude (trading/agents) + AirLLM local + sentimiento de  │
│            FinancIA ──► model.committee_views                               │
│ Medio      GARCH(1,1)-t, VaR Monte Carlo, HRP · predictor LightGBM (FreqAI) │
│            · predictor de FinancIA a 7 días                                 │
│ Rápido     filtro local (≤2,5 GB RAM, ≤10 s) ──► consenso ponderado + veto │
│ Riesgo     reglas fijas sin IA: exposición, pérdida diaria, VaR, liquidez   │
│ Ejecución  Freqtrade dry-run: bot_baseline (sin IA) vs bot_ai (A/B ≥4 sem.)  │
└─────────────────────────────────────────────────────────────────────────────┘
```

## Piezas

| Carpeta | Qué es | Entorno |
|---|---|---|
| raíz | FinancIA: agente de análisis, histórico, KPIs, predictor, dashboard Streamlit | `.venv` + `requirements.txt` |
| `trading/agents` | Agentes LangGraph de acciones y cripto. En trader-ia hacen de comité de la capa lenta | `uv` |
| `trading/trader-ia` | Freqtrade + modelos de riesgo y cartera + filtro, consenso y capa de riesgo | `uv` |
| `trading/trader-ia/slow_llm` | LLM grande en CPU con AirLLM (entorno aparte por PyTorch) | `uv` |

## Cómo se combinan

| Integración | Dirección | Dónde |
|---|---|---|
| Histórico de 10 años alimenta VaR, GARCH y pesos | `financia.ohlcv` → `market.ohlcv` | función SQL `market.import_financia_history`, cada hora |
| Predictor a 7 días vota en el consenso | `financia.predictions` → bot_ai | `AIFilterTrend._financia_predictor`; peso = acierto medido |
| Sentimiento vota en el consenso | FinancIA → `model.committee_views` | `scripts/publish_trading_signals.py`, cada 4h; peso 0 hasta medirlo |
| El agente consulta el trading | trader-ia → agente | herramienta `get_trading_status` (conexión de solo lectura) |

**Peso ganado por acierto.** Una fuente nueva vota desde el primer día, pero con peso 0: su voto se guarda en
`model.ai_decisions` y no mueve la decisión. El predictor de FinancIA gana peso solo con ≥30 predicciones
evaluadas y acierto de dirección > 50%: `peso = (acierto − 0,5) × 2`. El sentimiento sigue en 0 hasta que haya
datos suficientes para medirlo (ver `trading/trader-ia/DECISIONES.md`).

## Principios

1. **La IA nunca construye órdenes.** Los modelos emiten votos en [-1, 1]; el consenso (`trader/consensus.py`)
   los agrega y la capa de riesgo determinista (`trader/risk_gate.py`) tiene la última palabra.
2. **Fallo = no operar.** Si el filtro local falla, tarda más de 10 s o responde algo inválido, no se compra.
   Cualquier excepción en la comprobación de entrada también bloquea la compra.
3. **Medir antes de creer.** Cada capa se compara contra la estrategia base sin IA; si no mejora, se desactiva
   y queda registrado en `DECISIONES.md`.
4. **Sin mirar al futuro.** En backtest no se usan el VaR, el comité ni las predicciones de hoy.

# Base de datos

Un único PostgreSQL local, base **`trader_ia`**, con un esquema por responsabilidad. Se conecta por el socket
local con el usuario del sistema (sin contraseña en ningún archivo). Variables: `FINANCIA_DB_DSN` y
`TRADER_DB_DSN` (por defecto `dbname=trader_ia`).

```mermaid
erDiagram
    FINANCIA_OHLCV ||--o{ MARKET_OHLCV : "import_financia_history"
    MARKET_OHLCV ||--o{ RISK_VIEWS : "returns, rolling_daily, var_report"
    MARKET_OHLCV ||--o{ MODEL_PREDICTIONS : "prediction_accuracy"
    PORTFOLIO_TARGET_WEIGHTS ||--o{ RISK_MC_VAR : "VaR de la cartera"
    MODEL_COMMITTEE_VIEWS ||--o{ MODEL_AI_DECISIONS : "votos"
    FINANCIA_PREDICTIONS ||--o{ MODEL_AI_DECISIONS : "voto del predictor"
    MODEL_AI_DECISIONS }o--|| BOT_AI_TRADES : "compra o no"
```

## Esquemas

| Esquema | Lo escribe | Contenido |
|---|---|---|
| `financia` | FinancIA (`data/historical_db.py`) | Histórico diario de 10 años, predicciones a 7 días, KPIs (capa Gold) |
| `market` | `db/load_ohlcv.py`, `trader.bridges.history` | Velas de Freqtrade (1h, 4h, 1d) + histórico de FinancIA, funding, Fear & Greed |
| `model` | trader-ia | Predicciones, volatilidad, comité, decisiones de IA, registro de modelos |
| `risk` | trader-ia (`trader.jobs risk`) | VaR Monte Carlo + funciones de riesgo en SQL |
| `portfolio` | trader-ia (`trader.jobs risk`) | Pesos objetivo por método |
| `intel` | agente de tesis (`thesis ingest`) | Contexto macro de World Intel MCP: observaciones fechadas (VIX, DXY, curva de tipos, liquidez, tipos oficiales, índices, cripto) y noticias |
| `knowledge` | agente de tesis (CocoIndex) | Noticias con su embedding (`vector(384)`, índice HNSW coseno), recalculadas solo si cambian |
| `knowledge_search` | agente de tesis (txtai) | Índice híbrido de txtai: vectores (pgvector), texto (búsqueda de PostgreSQL) y contenido con filtros |
| `thesis` | agente de tesis | Investigaciones del RAG agéntico (`research`: respuesta citada, evidencia y su calificación), tesis, revisiones, confirmaciones humanas y cartera paper propia |
| `memory` | trader-ia (`trader.memory.cases`) | Memoria de casos parecidos con **pgvector**: cada vela de 1h como vector + su resultado a 24h |
| `bot_baseline`, `bot_ai` | Freqtrade | Operaciones, órdenes y cartera de cada bot del A/B |

## Tablas y vistas

| Objeto | Tipo | Qué guarda |
|---|---|---|
| `financia.ohlcv` | tabla | Velas diarias de cripto y acciones (`ts` en ms), PK `(asset_class, symbol, timeframe, ts)` |
| `financia.predictions` | tabla | Predicción a N días con precio real al vencer (`actual_price`) |
| `financia.kpis` | tabla | Snapshot append-only de KPIs por símbolo |
| `market.ohlcv` | tabla | Velas OHLCV, PK `(symbol, timeframe, ts)`, índice BRIN por fecha |
| `market.funding_rates`, `market.fear_greed` | tablas | Contexto de mercado |
| `market.returns` | vista | Retornos logarítmicos por vela |
| `model.predictions` | tabla | Predicciones de los modelos de trader-ia |
| `model.prediction_accuracy` | vista | Acierto de dirección de cada predicción contra el cierre futuro |
| `model.volatility_forecasts` | tabla | Sigma diaria prevista por GARCH(1,1)-t |
| `model.committee_views` | tabla | Votos del comité por activo; `source` = `claude`, `airllm:<modelo>`, `financia_sentiment` |
| `model.ai_decisions` | tabla | Cada decisión del bot con IA: compra o no, voto neto y **todos los votos** en `reason` |
| `model.runs` | tabla | Registro de modelos entrenados (parámetros y métricas en jsonb) |
| `risk.mc_var` | tabla | VaR/CVaR Monte Carlo de la cartera por método y horizonte (1 y 7 días) |
| `risk.rolling_daily` | vista | Volatilidad de 30 días anualizada y drawdown por activo |
| `portfolio.target_weights` | tabla | Pesos por método (`hrp`, `inverse_vol`, `min_variance`) |
| `memory.cases` | tabla | Vela de 1h: `emb vector(10)` (variables estandarizadas) y `fwd_ret` (rendimiento a 24h, NULL si aún no se conoce) |
| `memory.scaler` | tabla | Media y desviación usadas para estandarizar casos y señales nuevas |

## Funciones

| Función | Devuelve |
|---|---|
| `risk.daily_returns(p_days)` | Retornos diarios de los últimos `p_days` |
| `risk.var_report(p_days)` | Por activo: volatilidad, VaR 95/99 y CVaR 95/99 histórico y paramétrico |
| `risk.correlations(p_days)` | Correlación y beta entre cada par de activos |
| `portfolio.inverse_vol_weights(p_days)` | Pesos por inverso de la volatilidad, en SQL |
| `portfolio.var_hist(p_method, p_days)` | VaR histórico de la cartera con los últimos pesos del método |
| `market.import_financia_history(p_symbols)` | Copia las velas diarias de FinancIA que falten (nunca pisa) |

## Consultas útiles

```sql
-- Riesgo actual por activo (último año)
SELECT symbol, round(vol_annual::numeric, 3) AS vol, round(var95_hist::numeric, 4) AS var95,
       round(cvar95_hist::numeric, 4) AS cvar95
FROM risk.var_report(365) ORDER BY vol DESC;

-- A/B: resultado de cada bot (bot_ai.trades existe cuando arranca el bot con IA)
SELECT 'sin IA' AS bot, count(*) FILTER (WHERE NOT is_open) AS cerradas,
       round(sum(close_profit_abs)::numeric, 2) AS pnl_usdt FROM bot_baseline.trades
UNION ALL
SELECT 'con IA', count(*) FILTER (WHERE NOT is_open), round(sum(close_profit_abs)::numeric, 2) FROM bot_ai.trades;

-- Últimas decisiones de IA con sus votos
SELECT ts, symbol, allowed, round(confidence::numeric, 2) AS voto_neto, reason
FROM model.ai_decisions ORDER BY ts DESC LIMIT 20;

-- Acierto del predictor de FinancIA por activo (lo que decide su peso)
SELECT symbol, count(*) AS evaluadas,
       round(avg(CASE WHEN (actual_price > last_price) = (direction = 'bullish') THEN 100 ELSE 0 END), 1) AS acierto
FROM financia.predictions WHERE actual_price IS NOT NULL GROUP BY symbol;
```

```sql
-- Memoria de casos (pgvector): los 50 casos más parecidos a la última vela de BTC con resultado ya conocido
WITH q AS (SELECT emb, ts FROM memory.cases WHERE symbol = 'BTC/USDT' ORDER BY ts DESC LIMIT 1)
SELECT round(avg(fwd_ret)::numeric * 100, 2) AS rend_medio_24h_pct, count(*) AS casos
FROM (SELECT c.fwd_ret FROM memory.cases c, q
      WHERE c.symbol = 'BTC/USDT' AND c.ts <= q.ts - interval '24 hours' AND c.fwd_ret IS NOT NULL
      ORDER BY c.emb <-> q.emb LIMIT 50) s;
```

pgvector lo activa un superusuario una sola vez: `sudo -u postgres psql -d trader_ia -c "CREATE EXTENSION IF NOT EXISTS vector"`.

```sql
-- Contexto macro actual y su antigüedad (agente de tesis, esquema intel)
SELECT series, round(value::numeric, 3) AS valor, unit, observed_at::date AS fecha, date_part('day', age)::int AS dias
FROM intel.latest WHERE series ~ '^(macro|rates\.us10y|spread|liquidity\.us_net)' ORDER BY series;
```

El esquema completo de trader-ia está en [`trading/trader-ia/db/schema.sql`](../trading/trader-ia/db/schema.sql);
el de FinancIA se crea solo al conectar (`data/historical_db.py`).

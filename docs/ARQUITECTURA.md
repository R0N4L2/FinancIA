# Arquitectura

FinancIA analiza mercados; `trading/` simula la ejecución con riesgo controlado. **Nada opera con dinero
real**: todo el trading es paper o dry-run, y el paso a real solo lo puede dar el dueño del proyecto a mano.
Todo vive en **un solo PostgreSQL local** (base `trader_ia`), sin servicios en la nube.

## Vista general

```mermaid
flowchart TB
    subgraph FIN["FinancIA (raíz del repo)"]
        AG["Agente Claude<br/>18 herramientas"]
        SENT["Sentimiento<br/>F&G · noticias · Reddit"]
        PRED["Predictor ML<br/>a 7 días"]
        HIST["Backfill 10 años<br/>CCXT + yfinance"]
    end

    subgraph PG["PostgreSQL local · base trader_ia"]
        F[("financia.*<br/>ohlcv · predictions · kpis")]
        M[("market.* · model.* · memory.*<br/>risk.* · portfolio.*")]
        B[("bot_baseline.* · bot_ai.*")]
    end

    subgraph TR["trading/trader-ia"]
        SLOW["Capa lenta · cada 8h<br/>Claude + AirLLM + sentimiento"]
        MED["Capa media<br/>GARCH · VaR MC · HRP · LightGBM"]
        MEM["Memoria de casos<br/>pgvector · 50 vecinos"]
        FAST["Capa rápida<br/>filtro obligatorio: memoria de casos<br/>(umbral calibrado)"]
        CONS{"Consenso<br/>ponderado + veto"}
        RISK["Capa de riesgo<br/>reglas fijas, sin IA"]
        FT["Freqtrade dry-run<br/>bot sin IA vs bot con IA"]
    end

    HIST --> F
    PRED --> F
    SENT -->|voto| M
    F -->|import_financia_history| M
    F -->|predictor: voto| CONS
    M --> MED
    SLOW --> M
    M -->|votos del comité| CONS
    FAST --> CONS
    M --> MEM
    MEM -->|voto| CONS
    MED --> RISK
    CONS --> RISK
    RISK --> FT
    FT --> B
    M -. solo lectura .-> AG
    B -. solo lectura .-> AG
```

## Piezas

| Carpeta | Qué es | Entorno |
|---|---|---|
| raíz | FinancIA: agente de análisis, histórico, KPIs, predictor, dashboard Streamlit | `.venv` + `requirements.txt` |
| [`trading/agents`](../trading/agents) | Agentes LangGraph de acciones y cripto. En trader-ia hacen de comité de la capa lenta | `uv` |
| [`trading/trader-ia`](../trading/trader-ia) | Freqtrade + modelos de riesgo y cartera + filtro, consenso y capa de riesgo | `uv` |
| [`trading/trader-ia/slow_llm`](../trading/trader-ia/slow_llm) | LLM grande en CPU con AirLLM (entorno aparte por PyTorch) | `uv` |
| [`trading/thesis`](../trading/thesis) | Agente de tesis: RAG → analista → guard → revisor independiente → confirmación humana → paper. Trazas en Phoenix | `uv` |

**Despliegue:** los bots y el planificador de datos/riesgo corren en Docker (`trading/trader-ia/compose.yaml`, imagen oficial de
Freqtrade 2026.9); PostgreSQL, los modelos, el comité y la corrida diaria de FinancIA quedan en el host (systemd).

## Las tres velocidades

| Capa | Frecuencia | Qué hace | Si falla |
|---|---|---|---|
| Lenta | cada 8h | Comité: agentes de Claude (técnico, noticias, debate, trader), LLM local grande con AirLLM y sentimiento de FinancIA. Cada uno deja un voto por activo en `model.committee_views` (válido 9h) | Sus votos son opcionales: se decide sin ellos |
| Media | cada vela de 1h / cada día | GARCH(1,1)-t, VaR Monte Carlo, pesos HRP; predictor LightGBM (FreqAI), predictor de FinancIA a 7 días y memoria de casos parecidos (pgvector) | Sin VaR o pesos frescos (<48h) no se opera |
| Rápida | cada señal de compra | Filtro obligatorio: memoria de casos (pgvector) con umbral calibrado en 2024–2025. El filtro local de IA por HTTP queda opcional con peso 0 (ningún LLM local cumplió en este PC) | Sin voto de la memoria o por debajo del umbral, no se compra |

## Recorrido de una compra (bot con IA)

```mermaid
sequenceDiagram
    participant S as Estrategia (vela 1h)
    participant DB as PostgreSQL
    participant C as Consenso
    participant R as Capa de riesgo
    S->>S: señal base (cruce EMA20/50 sobre EMA200, RSI, ADX)
    S->>DB: votos del comité (<9h), predicción de FinancIA (<36h) y 50 casos parecidos (pgvector)
    S->>C: votos + pesos (el predictor, según su acierto)
    C-->>S: veto / falta voto obligatorio / bajo el umbral / media ponderada
    S->>R: exposición ≤30%, pérdida del día <2%, VaR, liquidez
    R-->>S: compra o no (cualquier error = no)
    S->>DB: model.ai_decisions con todos los votos
```

## Cómo se combinan FinancIA y el trading

| Integración | Dirección | Dónde |
|---|---|---|
| Histórico de 10 años alimenta VaR, GARCH y pesos | `financia.ohlcv` → `market.ohlcv` | función SQL `market.import_financia_history`, cada hora |
| Predictor a 7 días vota en el consenso | `financia.predictions` → bot con IA | `AIFilterTrend._financia_predictor`; peso = acierto medido |
| Sentimiento vota en el consenso | FinancIA → `model.committee_views` | `scripts/publish_trading_signals.py`, cada 8h; peso 0 hasta medirlo |
| El agente consulta el trading | trader-ia → agente | herramienta `get_trading_status` (conexión de solo lectura) |

**Peso ganado por acierto.** Una fuente nueva vota desde el primer día, pero con peso 0: su voto se guarda en
`model.ai_decisions` y no mueve la decisión. El predictor de FinancIA gana peso solo con ≥30 predicciones
evaluadas y acierto de dirección > 50%: `peso = (acierto − 0,5) × 2`. El sentimiento sigue en 0 hasta que haya
datos suficientes para medirlo. Ver [`DECISIONES.md`](../trading/trader-ia/DECISIONES.md).

## Recuperación de contexto (RAG)

| Qué se recupera | Cómo | Para quién |
|---|---|---|
| Situaciones pasadas parecidas y su resultado | pgvector: k vecinos más cercanos sobre 10 variables estandarizadas, solo casos con resultado conocido antes de la señal | Filtro obligatorio del bot con IA (`case_memory`, umbral calibrado en 2024–2025) |
| Noticias de las últimas 48h | Búsqueda web en vivo de Claude, con fuentes | Analista de noticias del comité |
| Noticias, Reddit, CoinGecko, Fear & Greed | Descarga y deduplicación, el texto entra en el prompt | Sentimiento de FinancIA |
| Estado del trading e histórico de 10 años | Herramientas SQL del agente (`get_trading_status`, `get_price_history_db`) | Agente de FinancIA |

Todo el texto recuperado (noticias, páginas web) se trata como **datos, nunca como instrucciones**.

## Principios

1. **La IA nunca construye órdenes.** Los modelos emiten votos en [-1, 1]; el consenso (`trader/consensus.py`)
   los agrega y la capa de riesgo determinista (`trader/risk_gate.py`) tiene la última palabra.
2. **Fallo = no operar.** Filtro caído, lento o con respuesta inválida, dato NaN, VaR ausente o caducado,
   libro de órdenes no disponible o cualquier excepción en la comprobación de entrada: no se compra.
3. **Medir antes de creer.** Cada capa se compara contra la estrategia base sin IA; si no mejora, se desactiva
   y queda registrado en `DECISIONES.md`.
4. **Sin mirar al futuro.** En backtest no se usan el VaR, el comité ni las predicciones de hoy.

Más detalle: [Base de datos](BASE_DE_DATOS.md) · [Instalación](INSTALACION.md) · [Operación](OPERACION.md) ·
[Seguridad](SEGURIDAD.md).

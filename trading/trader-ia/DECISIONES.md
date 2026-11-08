# Decisiones de trader-ia

Registro de lo que se decidió, con qué datos y cuándo. Una decisión solo se cambia con datos nuevos.

## 2026-10-29 · Predictor LightGBM (FreqAI): sin poder de veto

Backtests con comisión de 0,1% por lado, capa de riesgo determinista activa en la base.

| Periodo | Estrategia | Operaciones | Resultado | Profit factor | Máx. bajo el agua |
|---|---|---|---|---|---|
| 2024-04-15 → 2026-01-01 (desarrollo) | Base | 155 | −11,38% | 0,53 | 11,51% |
| | Base + predictor | 23 | +0,21% | 1,07 | 1,23% |
| 2026-01-01 → 2026-10-28 (reservado) | Base | 76 | **+2,08%** | **1,31** | 1,50% |
| | Base + predictor | 10 | −0,12% | 0,87 | 0,71% |

Mercado: +67,7% en desarrollo, −18,1% en el periodo reservado.

**Decisión:** el predictor no bloquea compras. Mejora en desarrollo sobre todo porque opera muy poco, y en
el periodo reservado empeora. No se reajusta mirando 2026 (sería sobreajustar). Se mantiene como voto
registrado en `model.predictions`; se le dará peso si su acierto en vivo (`model.prediction_accuracy`) lo justifica.

## 2026-10-29 · Modelos locales descartados sin descargar

| Modelo | Motivo |
|---|---|
| `mpuig/system-one-qwen3-0.6b` | Adaptador LoRA en formato MLX: su ficha exige Apple Silicon. Este PC es x86 con Linux. |
| `StrandsAgents/strands-decider-2B-hobson-v19` | Necesita la base `Qwen/Qwen3.5-2B-Base` (4,5 GB en bf16) más su cabeza de punteros: supera el límite de 2,5 GB de RAM. La versión GGUF Q8 (2 GB) no incluye esa cabeza. Además está entrenado para elegir herramientas en bucles de agentes, no para decisiones de mercado. |

Candidatos que sí se miden (latencia, RAM y acierto): FinBERT, CryptoBERT (ya en caché), Qwen3-0.6B Q4,
Qwen3-1.7B Q4 y Llama-3.2-1B Q4, frente a Claude.

## 2026-10-29 · Capa de riesgo determinista (los dos bots)

Sin IA, en `trader/risk_gate.py`: exposición ≤ 30% del equity, pérdida realizada del día < 2%,
VaR95 diario de la cartera ≤ 1% del equity (recorta el tamaño), deslizamiento estimado en el libro ≤ 0,5%.
Pesos por HRP. El VaR y el libro de órdenes solo se usan en vivo/dry-run (en backtest mirarían al futuro).
Cualquier dato inválido o libro no disponible bloquea la entrada.

## 2026-10-29 · Arranque del dry-run

El bot base (sin IA) arranca en dry-run 24/7 el 2026-10-29 a las 23:34 (esquema `bot_baseline`).
La comparación A/B dura como mínimo 4 semanas desde que arranque también el bot con IA.

## 2026-10-30 · Una sola base: PostgreSQL local (sin Supabase ni Vercel)

La cuenta de Vercel venció; se eliminan el dashboard Next.js (`web/`), la sincronización con Supabase y el
puente trader-ia → Supabase. FinancIA pasa de SQLite al esquema `financia` del mismo PostgreSQL (`trader_ia`).
El histórico de 10 años se copia a `market.ohlcv` con una función SQL (`market.import_financia_history`):
+10.214 velas diarias, desde 2017 para BTC/ETH.

## 2026-10-30 · Votos de FinancIA en el consenso: peso ganado por acierto

| Fuente | Peso inicial | Cómo gana peso |
|---|---|---|
| `financia_predictor` (Gradient Boosting a 7 días) | 0 | ≥30 predicciones evaluadas del par y acierto de dirección > 50%: `peso = (acierto − 0,5) × 2` |
| `committee:financia_sentiment` (Claude sobre F&G, noticias, Reddit) | 0 | Fijo en 0 hasta tener suficientes señales para medir su acierto |

Ninguna de las dos puede vetar (el predictor se acota a −0,999). Todos los votos se guardan en
`model.ai_decisions.reason` para medir cada fuente por separado.

## 2026-10-30 · Benchmark de filtros locales (227 señales de la base, 2024-04 → 2026-10)

| Modelo | Señales que deja pasar | Sin respuesta válida | Acierto de las que pasan (base 42,7%) | Latencia p50 / p95 | RAM |
|---|---|---|---|---|---|
| Qwen3-0.6B Q4 (genera texto) | 202 | 25 | 44,6% | 5,3 s / 12,8 s | 874 MB |
| Llama-3.2-1B Q4 (genera texto) | 132 | 95 | 41,7% | 7,8 s / 19,8 s | ver results.jsonl |

**Descartados:** el p95 supera el límite de 10 s (habría compras bloqueadas por tiempo), muchas respuestas no
válidas, y la mejora de acierto es nula o negativa. Pendiente: Qwen3-1.7B (texto) y Qwen3-1.7B leído con jevify.

## 2026-10-30 · Velas de 1h (no 30m) y comité cada 8h

Backtest de la base con velas de 30 minutos: mejor en desarrollo (−7,3% frente a −11,4%), pero **peor en el
periodo reservado 2026** (−1,3%, PF 0,87, frente a +2,1%, PF 1,31 con 1h), con casi el doble de operaciones y
comisiones. Se mantienen las velas de 1h. El comité pasa de cada 4h a **cada 8h** (la mitad de coste de Claude);
su voto vale 9h para no caducar entre reuniones.

## 2026-10-30 · Memoria de casos parecidos (RAG sobre la propia historia, pgvector)

pgvector 0.6.0 en el mismo PostgreSQL (mejor que Qdrant/Chroma/FAISS a este volumen: una sola base, filtro
temporal y cruce con resultados en una consulta, sin servicio ni RAM extra). `memory.cases`: 122.990 velas de 1h
(5 pares, 2024-01 → 2026-10) con 10 variables estandarizadas y su rendimiento a 24h. Ante una señal se buscan los
50 casos más parecidos del par con resultado ya conocido (ts + 24h ≤ señal): sin mirar al futuro.

| Benchmark (227 señales) | Señales | Ganadoras | Media por operación | Latencia p50 | RAM |
|---|---|---|---|---|---|
| Base (todas) | 227 | 42,7% | −0,41% | — | — |
| Filtradas por casos parecidos | 113 | 42,5% | −0,45% | 22 ms | 210 MB |

**Decisión:** no mejora la selección (reduce la pérdida total solo por operar la mitad). Queda como voto
`case_memory` con **peso 0** en el bot con IA, registrado para medirlo en vivo. No se ajusta k mirando estas señales.

## 2026-10-30 · Límite del filtro local: 30 s (antes 10 s)

En esta CPU (4 hilos, sin GPU) el modelo lee el prompt a ~25 tokens/s: una señal (~140 tokens) más la pregunta
(~45) cuesta 8–9 s con Qwen3-1.7B, justo en el límite de 10 s. Con velas de 1h, esperar 30 s antes de comprar no
cambia la entrada, así que el límite pasa a **30 s** (`FILTER_TIMEOUT_S` en el bot y `TIMEOUT_S` en el benchmark).
La regla del plan se mantiene: si el modelo falla o supera el límite, no se compra.

**jevify con llama.cpp nativo.** El servidor de llama-cpp-python reserva probabilidades para todo el vocabulario
en cada posición (`logits_all`) y superó los 2,5 GB (systemd lo cortó por memoria, como debe). Se usa el binario
oficial `llama-server` (llama.cpp b11986, CPU, verificado por SHA-256) en `bin/`, con un solo slot para reutilizar
la caché del prefijo: con el estado en caché, cada pregunta extra cuesta 170–370 ms.

Nota: Qwen3-0.6B, Llama-3.2-1B y Qwen3-1.7B (texto) se midieron con el límite de 10 s, y parte de sus fallos fueron
por tiempo. Los dos primeros siguen descartados porque las señales que dejan pasar no son mejores. Qwen3-1.7B (texto)
falló casi siempre por tiempo, así que se vuelve a medir con 30 s.

## 2026-10-30 · Bots en Docker

Los bots (`bot-baseline`, `bot-ai`) y el planificador de datos y riesgo pasan a Docker Compose sobre la imagen oficial
`freqtradeorg/freqtrade:2026.9_freqai` (+ psycopg, arch, pyportfolioopt, httpx con las versiones de uv.lock).
PostgreSQL y los modelos siguen en el host (socket local, uid 1000, sin contraseñas). Comprobado: el mismo backtest
dentro del contenedor da el mismo resultado (76 operaciones, +2,08%, PF 1,31) y las tareas de datos y riesgo corren
bien en el planificador. El relevo del bot base (systemd → Docker) se hizo sin operaciones abiertas. El comité y la
corrida diaria de FinancIA siguen en systemd (PyTorch y Prophet harían la imagen mucho más pesada).

Tras la caída del 28-10 (SOL −6,6%, XRP −6,7%), GARCH subió la volatilidad prevista (BNB 1,8% → 3,3% diario) y el
VaR95 diario de la cartera HRP pasó de 2,93% a 4,12%: la capa de riesgo recorta los tamaños al 81%.

## 2026-11-08 · Arranque del bot con IA: filtro de memoria de casos (A/B)

Ningún LLM local cumple en este PC: los que generan texto son lentos o no mejoran las señales, y Qwen3-1.7B con
jevify (límite de 30 s, 227/227 respuestas, 2,1 GB) **rechaza todas las señales**. La memoria de casos (pgvector)
es la única fuente con evidencia: con el umbral elegido solo con señales de 2024–2025 (`trader.bench.calibrate`,
voto ≥ 0,63), en 2026 deja pasar 15 de 72 señales con +0,83% por operación frente a +0,29% de la base.

**Configuración del bot con IA** (`AIFilterTrend`): `case_memory` obligatorio, umbral 0,63, peso 1. El resto de
fuentes (comité de Claude, AirLLM, sentimiento de FinancIA, filtro local) pasan a **peso 0** —antes Claude 2 y
AirLLM 1, fijados a ojo— y quedan registradas para medirlas en vivo. Predictor de FinancIA: peso por acierto.

| Backtest 2026 (reservado) | Operaciones | Resultado | Profit factor |
|---|---|---|---|
| Bot sin IA | 76 | +2,08% | 1,31 |
| Bot con memoria de casos | 16 | +1,03% | 2,09 |

**Arranque:** 2026-11-08 03:27 UTC, Docker (`bot-ai`, esquema `bot_ai`). Con ~1,6 operaciones al mes, 4 semanas
no bastan para concluir: el informe semanal (`trader.report`, domingos 23:30 UTC) evalúa además **cada decisión
en sombra** (rendimiento a 24h de lo que dejó pasar frente a lo que bloqueó). Las decisiones del backtest ya no se
registran en `model.ai_decisions` (solo en vivo).

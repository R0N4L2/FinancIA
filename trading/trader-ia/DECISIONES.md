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

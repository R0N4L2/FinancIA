# Como se genero el trading bot

> Estado al 2026-12-13. Las reglas para cualquier agente estan en [`AGENTS.md`](../AGENTS.md) y la arquitectura en [`ARQUITECTURA-ARNES.md`](ARQUITECTURA-ARNES.md). **Proyecto en simulacion:** paper trading en acciones y testnet en crypto. No hay dinero real conectado. **No existe garantia de ganancias.** Todos los resultados son backtests y no predicen el futuro.

## 1. Idea general
El bot se construyo con **Claude Code** (agente de programacion de Anthropic), siguiendo un kit de micro-prompts por fases (`kit_trading_v5`). Cada fase termina con una parada y la aprobacion del dueno. La IA programa, prueba y propone; **las ordenes las genera solo codigo determinista sometido a un gestor de riesgo**. Ningun modelo de lenguaje envia ordenes.

Principios que gobiernan todo el proyecto:
1. **Simulacion primero.** El dinero real esta bloqueado en codigo y en configuracion hasta una autorizacion escrita del dueno (fase 11).
2. **Los limites de riesgo viven en codigo**, en archivos bloqueados (propietario root, inmutables, con hash sha256). La IA no puede editarlos; solo propone cambios.
3. **Las claves nunca pasan por la IA.** Se guardan con un script que las pide sin mostrarlas, en una terminal aparte.
4. **Nada se da por funcionando sin probarlo.**
5. **Los umbrales de aprobacion de una estrategia nunca se bajan** para que una estrategia pase.

## 2. Equipo y herramientas
- **Equipo:** laptop de 2015-2016 (i7-5500U, 8 GB de RAM, SSD de 480 GB, sin bateria util) con Linux Mint. Por los recursos limitados: un proceso pesado a la vez, `nice`, 2 hilos y datos con Polars en modo perezoso.
- **IA:** Claude Code con tres subagentes:
  - `lector` (solo lectura, documentos y web, con citas);
  - `implementador` (escribe codigo y pruebas segun especificacion);
  - `esceptico` (auditor de solo lectura que busca anticipacion, sobreajuste y costos omitidos).
- **Conectores MCP**, todos solo con claves de simulacion y sin herramientas de ordenes:
  - Alpaca: `alpaca-mcp-server` 2.4.1, paper, sin el toolset de trading;
  - CCXT: `ccxt-mcp` 0.1.3, sin claves;
  - Context7: documentacion;
  - Serena: navegacion de codigo.
- **Memoria del proyecto:** un vault de Markdown (visible en Obsidian) con estrategias, bitacora, analisis y lecciones. Las notas de operaciones las genera un script desde el diario del bot, nunca la IA a mano.
- **Alertas:** Telegram. Las envia el bot o su vigilante, nunca la IA.

## 3. Fases del kit
| Fase | Contenido | Estado |
|---|---|---|
| 00 | Reglas permanentes (`CLAUDE.md` bloqueado) | completada |
| 01 | Base del equipo: energia, red, Python con uv, Node, vault, extraccion de texto, bloqueos | completada |
| 02 | Contenedores (opcional) | omitida (ninguna fase posterior depende de ella) |
| 03 | Claves de simulacion, MCP, subagentes, Telegram | completada |
| 04 | Contrato de diseno (`DESIGN_APPROVED.md`), aprobado y bloqueado por el dueno | completada |
| 05 | Construccion del motor, datos, backtest y validacion estadistica | **en curso** |
| 06-07 | Jueces LLM (opcional: solo pueden vetar una senal, nunca crear ordenes) | pendiente |
| 08-09 | ML (opcional, con enmienda) | pendiente |
| 10 | Paper trading en vivo, bitacora, dashboard y vigilante | pendiente |
| 11 | Dinero real | **bloqueado** |
| 12 | Auditoria JEV (panel de 9 jueces expertos que califica los prompts del kit) | pendiente |

## 4. Contrato de diseno (resumen)
- **Motor propio en Python 3.13.** Decide cada 30 min y ejecuta en velas de 5 min.
  - Todo en UTC; las velas se etiquetan por su hora de apertura, con un margen de publicacion de 60 s.
  - Hay un control de anticipacion: si algo intenta usar datos futuros, el motor lanza `LookAheadError`.
- **Activos (lista blanca):** SPY, QQQ, AAPL, MSFT y NVDA (Alpaca paper, datos IEX); BTC/USDT y ETH/USDT (Binance Spot Testnet). Solo spot y solo largos, sin apalancamiento.
- **Riesgo:**
  - 1 % por operacion; perdida diaria maxima del 2 % (se detiene hasta el dia siguiente UTC); drawdown maximo del 10 % (se detiene hasta revision).
  - Maximo 3 posiciones y 20 % de exposicion por simbolo. Stop-loss obligatorio y residente en el broker.
  - Filtro de costos k = 2: solo se opera si la ganancia esperada supera al menos dos veces el costo estimado.
  - Las acciones se cierran antes del fin de la sesion.
- **Dinero en `Decimal`**, creado desde texto, con redondeo al tick y al lote. La estadistica usa float64 y cruza una unica frontera documentada.
- **Ordenes idempotentes:** cada orden lleva un `client_order_id` determinista (sha256).
- **Durabilidad ante cortes de luz:** diario jsonl con fsync por evento y SQLite en modo WAL.
- **Interruptor `KILL`:** si existe el archivo, no se abren posiciones nuevas.
- **Dependencias fijadas:** polars, duckdb, numpy, scipy, pyyaml, ccxt, alpaca-py. Prohibidas: torch, tensorflow, xgboost, jupyter, matplotlib y streamlit (salvo enmienda).

### Umbrales de aceptacion (lista cerrada de 7)
1. Resultado neto positivo fuera de muestra (OOS), despues de costos.
2. Al menos 300 operaciones OOS.
3. Deflated Sharpe Ratio >= 0,95.
4. PBO (probabilidad de sobreajuste) < 0,5.
5. Estabilidad: mover cada parametro +-20 % no cambia el signo del resultado.
6. Percentil 95 del drawdown en Monte Carlo <= 10 %.
7. Historial suficiente: al menos T ~ 7,85 / SR_anual^2 anos.

## 5. Lo construido en la fase 05
- **Datos:**
  - Binance (publico, sin claves): BTC y ETH en velas de 5 min, de 2018-01 a 2026-11, unas 936 mil velas por par.
  - Alpaca IEX: acciones en velas de 5 min, de 2020-07 a 2026-11.
  - Se guardan en Parquet mensual, con un informe de calidad que registra los huecos.
- **Gestor de riesgo** con orden de evaluacion fijo y cobertura de pruebas de al menos 95 %.
- **Motor de backtest** con modelo de costos:
  - spread de Corwin-Schultz;
  - impacto eta * sigma * sqrt(Q/ADV), y se descarta la operacion si Q/ADV supera 1 %;
  - comisiones reales;
  - sensibilidad con costos x1, x1,5 y x2.
- **Estrategia candidata `macd_tendencia_v1`:** MACD con stop por ATR y filtro previo determinista.
- **Modulo de validacion estadistica:**
  - Deflated Sharpe Ratio (SR no anualizado, curtosis total, N = todos los intentos registrados);
  - PBO por CSCV con S = 16;
  - Benjamini-Hochberg;
  - Monte Carlo: bootstrap estacionario por bloques y remuestreo de operaciones;
  - walk-forward con ventanas declaradas de antemano;
  - desglose por regimen;
  - alfa y beta frente a la referencia pasiva.
- **El protocolo de validacion se confirmo en git antes de correrlo**, para que no se pueda ajustar despues de ver los resultados.
- **Registro de intentos:** todos, tambien los fallidos, quedan en `research/experiments.jsonl`, porque alimentan el DSR y el PBO.
- **`just preflight`:** un chequeo previo unico que revisa el contrato, los archivos protegidos, el modo live bloqueado, el `KILL`, las dependencias, la ausencia de instrucciones no autorizadas y que las pruebas, el estilo y los tipos esten en verde.
- **Calidad:** 151 pruebas automaticas, ruff y mypy estricto en verde.

## 6. Resultados hasta ahora (backtest, simulacion)
| Prueba | Resultado |
|---|---|
| Crypto 30 min (BTC, ETH) | 0 operaciones: la ventaja bruta media (0,05 a 0,09 %) no cubre las comisiones (0,20 % ida y vuelta). El filtro de costos bloqueo todas las entradas. |
| Acciones 30 min, 2020-07 a 2026-11 | 1506 operaciones; +8,8 % en ~6,3 anos; Sharpe 0,46; drawdown maximo 7,33 %; exposicion media 8,7 % |
| Sensibilidad de costos (acciones) | Neto x1 +8779 USD; x1,5 +6859 USD; x2 +6121 USD. No es fragil frente a los costos. |
| Referencia (comprar y mantener, mismo periodo) | SPY +148 %, QQQ +165 %, NVDA +1386 %: muy superior a la estrategia |
| Validacion formal (7 umbrales) | En curso. Con Sharpe 0,46 harian falta ~37 anos de historia: lo mas probable es que **no pase** el umbral 7. |

## 7. Lecciones (aceptadas por el dueno el 2026-12-13)
- **Las claves nunca se pegan en un chat.** Si ocurre, se consideran expuestas y se rotan.
- **A 30 min en crypto, los costos superan la ventaja de una regla de tendencia simple.** Hay que buscar marcos mas largos o estrategias con un movimiento esperado mayor.
- **Un buen resultado en el periodo de entrenamiento no basta.** Se exige validacion fuera de muestra, con todos los intentos contados.

## 8. Que se evaluo y se descarto
- **Agentes autonomos con billetera propia** (por ejemplo, Conway-Research/automaton): gastan dinero real sin aprobacion humana y se replican solos.
- **Frameworks que reescriben sus propias reglas de seguridad** (por ejemplo, google-research/harness2), o que usan otros proveedores de IA.
- **Perpetuos, apalancamiento, oro e indices CFD:** el contrato solo permite spot.
- **Modelos locales, deep learning y Streamlit** en este equipo: falta de RAM y de GPU, y estan prohibidos en el contrato.
- **Idea adoptada sin instalar nada:** el revisor de "ojos frescos" (google/elephant-goldfish-model). Se aplica con el subagente `esceptico`.

## 8b. Investigacion previa: crypto a 2 h con mas pares
Es un estudio del mercado, no de la estrategia, asi que no cuenta como intento.
- A 2 h, el ATR de BTC es el doble que a 30 min, y las altcoins se mueven entre 1,5 y 2 veces mas que BTC: hay mas margen frente a la comision.
- La correlacion media entre pares es 0,59. Con 5 a 20 pares quedan solo ~1,5 apuestas independientes.
- Para evitar el sesgo de supervivencia, el universo se elige por liquidez de 2019. Eso incluye EOS, retirado en 2025, que debe estar en el backtest hasta su retiro.
- Queda propuesta como enmienda: `macd_tendencia_v2h`.

## 9. Proximos pasos
1. Terminar la validacion formal de `macd_tendencia_v1` en acciones y en crypto.
2. Si no pasa, documentar la leccion y proponer candidatas por enmienda: ruptura de Bollinger, rango de apertura y marcos de 1 h o 4 h en crypto.
3. Fase 10: paper trading en vivo, vigilante con alertas por Telegram y dashboard (informe HTML estatico).
4. Dinero real solo tras meses de paper, con la revision y la autorizacion escrita del dueno, en una cuenta del sistema separada.

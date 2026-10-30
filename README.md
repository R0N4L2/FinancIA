# trading-agents

Sistema multiagente de **paper trading** (dinero simulado) con Claude y LangGraph.

```
datos de mercado ──► analista (Claude) ──► gestor de riesgo (Claude) ──► límites duros (código) ──► ejecutor (paper)
```

| Paso | Qué hace |
|---|---|
| Datos | Descarga velas diarias con yfinance y calcula indicadores (SMA, RSI, MACD, Bollinger, ATR) en `market_data.py` |
| Analista | Claude emite BUY/SELL/HOLD con confianza y motivo por cada símbolo |
| Gestor de riesgo | Claude decide qué órdenes proponer viendo señales, cartera y límites |
| Límites duros | `enforce_limits()` recorta o bloquea órdenes: tamaño máximo por posición, pérdida diaria máxima, confianza mínima, solo símbolos permitidos, no vender sin posición |
| Ejecutor | Simulador local (`paper_portfolio.json`) o cuenta **paper** de Alpaca si hay claves |

El programa se niega a arrancar si `TRADING_MODE` no es `paper` o si `ALPACA_PAPER` no es `true`.

## Uso

```bash
cp .env.example .env              # y añade ANTHROPIC_API_KEY
uv run trading-agents --dry-run   # analiza y propone, sin ejecutar
uv run trading-agents             # un ciclo, ejecutando en paper
uv run trading-agents --every 60  # un ciclo cada 60 minutos
uv run pytest                     # tests (no llaman a la API)
```

Para reiniciar la cartera simulada, borra `paper_portfolio.json`.

---

# Agentes cripto (`crypto-agents`)

Mezcla de las arquitecturas con más respaldo: la estructura de firma de TradingAgents, la memoria y reflexión de FinMem, y el patrón híbrido en el que el código tiene la última palabra sobre el riesgo.

```
datos (ccxt + Fear&Greed + funding + sentimiento CryptoBERT)
   └─► guardia: stop-loss / take-profit por ATR (código, se ejecuta siempre)
         ├─► analista técnico (Claude) ─┐
         └─► analista de noticias (Claude + búsqueda web) ─┤
                                          ├─► investigador alcista (Claude) ─┐
                                          └─► investigador bajista (Claude) ─┤
                                                                             └─► trader (Claude + memoria + lecciones)
                                                                                   └─► gestor de riesgo (Claude)
                                                                                         └─► límites duros (código)
                                                                                               └─► ejecutor paper
                                                                                                     └─► reflexión cada N ciclos (Claude)
```

| Capa | Quién decide | Qué hace |
|---|---|---|
| Datos | Código | Velas de 4h y diarias de Binance (públicas, sin claves), indicadores, Fear & Greed, tasas de funding |
| Sentimiento | Modelo local | CryptoBERT clasifica los titulares RSS de las últimas 48 h (CoinDesk, Cointelegraph, Decrypt) y da un score de -1 a 1 por activo. Opcional: si falta el extra o fallan los feeds, el ciclo sigue sin él |
| Guardia | Código | Vende automáticamente si el precio toca el stop (2×ATR) o el objetivo (4×ATR), antes de cualquier llamada a la IA |
| Analistas | Claude | Analista técnico y analista de noticias, en paralelo |
| Debate | Claude | Investigador alcista contra bajista, en paralelo |
| Trader | Claude | Decide BUY/SELL/HOLD con el debate, la cartera, sus decisiones pasadas con su resultado y sus lecciones |
| Riesgo | Claude + código | El gestor aprueba o recorta; después el código aplica los límites: 10% por posición, 50% de exposición total, 3% de pérdida diaria, confianza mínima 0,6 |
| Ejecutor | Código | Simulador con comisión del 0,1% y deslizamiento del 0,05% |
| Reflexión | Claude | Cada 6 ciclos revisa qué decisiones acertaron y actualiza hasta 8 lecciones |

6 llamadas a Claude por ciclo (7 cuando toca reflexión).

```bash
uv run crypto-agents --dry-run -v    # analiza y muestra el debate, sin ejecutar ni guardar
uv run crypto-agents                 # un ciclo en paper
uv run crypto-agents --every 240     # un ciclo cada 4 horas (una vela de 4h)
uv run crypto-agents --report        # cartera, métricas vs BTC y lecciones
```

Para activar el sentimiento local (la primera vez descarga el modelo, unos 500 MB):

```bash
uv sync --extra sentiment
```

Con `CRYPTO_SENTIMENT_MODEL=ProsusAI/finbert` se usa FinBERT, y con `CRYPTO_USE_SENTIMENT=false` se desactiva.

El estado se guarda en `data/` (cartera, diario de decisiones, lecciones). Borra esa carpeta para empezar de cero.

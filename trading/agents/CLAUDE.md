# trading-agents

Agentes de IA (Claude + LangGraph) para **paper trading** de acciones y cripto. Todo es dinero simulado. El README explica la arquitectura con detalle; aquí solo va lo que hace falta para trabajar en el código.

## Comandos

```bash
uv run pytest                        # tests; no llaman a la API ni a la red
uv run trading-agents --dry-run      # acciones: analiza sin ejecutar (llama a Claude, cuesta dinero)
uv run crypto-agents --dry-run -v    # cripto: analiza y muestra el debate (6 llamadas a Claude)
uv run crypto-agents --report        # cartera, métricas y lecciones; no llama a Claude
uv sync --extra sentiment            # extra opcional CryptoBERT (~500 MB al primer uso)
```

Python 3.12, gestionado con `uv`. Los comandos `--dry-run` y los ciclos reales gastan créditos de la API de Anthropic: no los ejecutes sin que te lo pidan.

## Mapa del código (`src/trading_agents/`)

| Acciones | Cripto (`crypto/`) | Qué es |
|---|---|---|
| `__init__.py` | `__init__.py` | CLI (`main`) |
| `config.py` | `config.py` | Ajustes desde `.env` |
| `graph.py` | `graph.py` | Grafo LangGraph del ciclo |
| `agents.py` (incluye `enforce_limits`) | `agents.py` | Prompts y llamadas de cada agente |
| — | `llm.py` | `ask_structured` / texto libre contra la API de Anthropic |
| `models.py` | `models.py` | Modelos Pydantic (señales, órdenes, revisiones) |
| `broker.py` | `broker.py` | Ejecutor paper (local o Alpaca paper) |
| `market_data.py` | `data.py` | Velas e indicadores (yfinance / ccxt) |
| — | `risk.py` | `enforce_limits` y `protective_exits` |
| — | `memory.py`, `metrics.py`, `sentiment.py` | Diario y lecciones, métricas vs BTC, CryptoBERT |

Tests en `tests/`: `test_core.py` (acciones), `test_crypto.py`, `test_sentiment.py`.

## Reglas que no se rompen

- **Solo paper trading.** `config.py` aborta si `TRADING_MODE != paper` o `ALPACA_PAPER != true`. No relajes esas comprobaciones.
- **Los límites de riesgo viven en código** (`enforce_limits`, `protective_exits`) y se aplican después de los modelos. Un prompt nunca sustituye a un límite en código.
- **Los tests no usan red ni API**: simula las llamadas a Claude y a los exchanges con `monkeypatch` sobre las funciones de `agents` y `graph` (ejemplo: `test_full_graph_with_mocked_agents` en `tests/test_crypto.py`).
- Después de cualquier cambio, `uv run pytest` debe pasar.
- No leas ni muestres `.env`; las variables están documentadas en `.env.example`.
- El estado de ejecución (`paper_portfolio.json`, `data/`) está en `.gitignore` y se puede borrar para reiniciar.

## Estilo

Código, comentarios, docstrings y mensajes en **español**. Módulos pequeños, docstring de una línea al principio de cada archivo.

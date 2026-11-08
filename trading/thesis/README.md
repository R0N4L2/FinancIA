# thesis — agente de tesis de trading (solo paper)

Agente que investiga con RAG, redacta una **tesis de trade** (entrada, stop obligatorio, tamaño, horizonte,
confianza), la pasa por un **guard** determinista y un **revisor independiente** (otro modelo), y solo con tu
**confirmación** la abre en una cartera paper propia. Nunca opera con dinero real. No es asesoría financiera.

Forma parte del monorepo FinancIA y reutiliza su PostgreSQL local (base `trader_ia`), pgvector y la capa de
riesgo de `trading/trader-ia`. Arquitectura general: [docs/ARQUITECTURA.md](../../docs/ARQUITECTURA.md).

## Estado por fases

| Fase | Contenido | Estado |
|---|---|---|
| 0 · Base | Configuración (solo paper, revisor ≠ analista, límites), logging JSON con `trace_id`, trazas OpenTelemetry → Phoenix, esquema `thesis`, CLI `thesis status` | ✅ |
| 1 · Ingesta | World Intel MCP (macro, tipos, bancos centrales, SEC) + mercado → esquema común | pendiente |
| 2 · Conocimiento | CocoIndex (incremental) → txtai sobre pgvector | pendiente |
| 3 · RAG agéntico | Elige fuente/herramienta y reintenta si la evidencia es débil | pendiente |
| 4 · Decisión | Analista (`claude-sonnet-5-5`) → tesis, sin ejecutar | pendiente |
| 5 · Control | Guard determinista → revisor (`claude-opus-5-5`) → `thesis approve/reject` | pendiente |
| 6 · Paper | Cartera `thesis.paper_positions`, métricas | pendiente |
| 7 · Observabilidad | Instrumentación de cada llamada LLM/herramienta, coste por decisión | base lista (Phoenix) |

## Puesta en marcha

```bash
cd ~/FinancIA/trading/thesis
uv sync
cp .env.example .env                      # ANTHROPIC_API_KEY la escribes tú (fases 3–5)
psql -d trader_ia -f db/thesis.sql        # esquema thesis
docker compose up -d phoenix              # trazas en http://127.0.0.1:6006 (proyecto "thesis")
uv run thesis status
uv run pytest
```

`thesis status` muestra el modo, los modelos, los límites y si PostgreSQL y Phoenix responden.

## Reglas que no se rompen

- **Solo paper.** `config.py` aborta si `TRADING_MODE` no es `paper`.
- **El revisor nunca es el analista.** `config.py` aborta si los dos modelos coinciden.
- **Límites con techo en código:** posición ≤ 10% y riesgo por tesis ≤ 1% del capital paper; el `.env` puede
  bajarlos, no subirlos.
- **La base de datos también los impone:** una tesis sin stop, con el stop por encima de la entrada, con el
  objetivo por debajo o con un tamaño fuera de límites no se puede ni guardar (`db/thesis.sql`).
- **Solo una confirmación humana** (`thesis.confirmations`) pasa una tesis a `approved`; caduca a las 2 h.
- **Sin secretos en los logs:** las claves `sk-ant-…` se ocultan antes de escribir.
- **Phoenix es local:** solo en `127.0.0.1`, sin telemetría, sin asistente, sin sandboxes ni bash.

## Supuestos y riesgos pendientes

- RAM: Phoenix usa ~500 MB (límite 700 MB). Con los bots, el planificador y PostgreSQL queda margen; el modelo
  de embeddings de la fase 2 debe ser pequeño (CPU).
- Coste: Opus como revisor es caro; la fase 7 medirá el coste real por decisión.
- World Intel MCP no está en PyPI: se instalará desde GitHub, fijado a un commit y revisado antes (fase 1).
- Las fases 3–5 necesitan `ANTHROPIC_API_KEY`.
- Las trazas guardan prompts y respuestas: no salen del PC, pero conviene no meter datos personales en ellas.

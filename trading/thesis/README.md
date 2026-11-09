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
| 1 · Ingesta | World Intel MCP → esquema `intel` (observaciones fechadas + noticias); OHLCV sigue en `market.ohlcv`. `thesis ingest` | ✅ |
| 2 · Conocimiento | Noticias → CocoIndex (embeddings incrementales, `knowledge.news` + HNSW) → txtai (búsqueda híbrida en `knowledge_search`). `thesis index`, `thesis search` | ✅ |
| 3 · RAG agéntico | Claude elige herramienta (noticias, macro, velas); el código califica la evidencia y pide reformular si es débil; respuesta citada en `thesis.research`. `thesis research` | ✅ |
| 4 · Decisión | Señales técnicas en código + investigación → analista (`claude-sonnet-5-5`, JSON por esquema) → límites en código → tesis en borrador. `thesis propose`, `thesis list`. Sin ejecutar | ✅ |
| 5 · Control | Guard determinista → revisor independiente (`claude-opus-5-5`) → tu confirmación (`thesis pending/approve/reject`), con auditoría y ciclo de vida impuesto por la base de datos | ✅ |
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
uv run pytest                             # RUN_LIVE=1 uv run pytest tests/test_live.py  -> contra las APIs reales
```

### Fase 1: ingesta de contexto (World Intel MCP)

World Intel MCP no está en PyPI: se instala aparte, aislado y **fijado al commit revisado** `fdebf9a` (2026-10-18).
Solo recibe `PATH` y su carpeta de caché: ninguna clave ni variable del agente. Usa APIs públicas sin clave.

```bash
git clone https://github.com/marc-shade/world-intel-mcp.git vendor/world-intel-mcp
git -C vendor/world-intel-mcp checkout fdebf9a8de6e00ed688053dd647cafedc179708b
uv venv --python 3.12 vendor/world-intel-mcp/.venv
uv pip install --python vendor/world-intel-mcp/.venv/bin/python -e vendor/world-intel-mcp
psql -d trader_ia -f db/intel.sql
uv run thesis ingest                      # ~6 s: 7 herramientas -> intel.observations / intel.news
```

| Herramienta | Series (`intel.observations`) |
|---|---|
| `intel_macro_signals` | `macro.fear_greed`, `macro.dxy`, `macro.vix`, `macro.gold`, `rates.us10y`, `crypto.btc_dominance` |
| `intel_yield_curve` | `rates.us3m` … `rates.us30y`, `spread.us3m10y`, `spread.us2s10s` (si viene), `curve.inverted` |
| `intel_net_liquidity` | `liquidity.us_net`, `liquidity.fed_assets`, `liquidity.tga`, `liquidity.reverse_repo` |
| `intel_central_bank_rates` | `cb.<país>.policy_rate` (**hoy caducados**: tabla interna del servidor de 2025, sin `FRED_API_KEY`) |
| `intel_market_quotes` | `index.gspc`, `index.ixic`, `index.n225`, … |
| `intel_crypto_quotes` | `crypto.<símbolo>.price`, `crypto.<símbolo>.market_cap` |
| `intel_news_feed` | `intel.news`: categorías finance, energy, geopolitics, government (deduplicadas, sin HTML) |
| RSS propio (`ingest/rss.py`) | `intel.news`: **crypto** (CoinDesk, CoinTelegraph) y **central_bank** (Fed, BCE) |

Cada observación guarda la **fecha que describe**, no la de descarga, y `thesis ingest` avisa de las series
**caducadas** (más de 3 días; 21 la liquidez semanal; 120 los tipos oficiales). Una herramienta que falla no
detiene al resto (código de salida 2). La vista `intel.latest` da el último valor de cada serie y su antigüedad.

### Fase 2: base de conocimiento (CocoIndex + txtai)

```bash
uv run thesis index                       # CocoIndex: solo embebe lo nuevo/cambiado; txtai: sincroniza por hash
uv run thesis search "bitcoin ETF flows" --k 5 [--since 2026-11-01] [--category crypto]
```

| Pieza | Qué hace | Dónde |
|---|---|---|
| Modelo | `BAAI/bge-small-en-v1.5` (MIT, 134 MB, 384 dim., CPU ~50 textos/s); a las consultas se les añade la instrucción de BGE | caché de Hugging Face |
| CocoIndex 1.0.26 | `intel.news` → título + resumen → embedding normalizado → `knowledge.news` con índice HNSW (coseno). Incremental: lo ya indexado no se recalcula, lo borrado desaparece | estado en `~/.local/state/thesis/cocoindex.db` |
| txtai 9.14 | Búsqueda **híbrida**: pgvector (semántica) + texto de PostgreSQL (palabras clave) + filtros SQL (`category`, `published_at`). Reutiliza los vectores de CocoIndex: el modelo solo procesa las consultas | esquema `knowledge_search`; configuración en `~/.local/state/thesis/index-knowledge_search` |

Detalles de integración: txtai no puede fijar el esquema con psycopg 3, así que el `search_path` va en la URL
(`esquema,public`, porque el tipo `vector` vive en `public`); la función de vectores se pasa directamente, sin activar
`ALLOW_RESOLVE_TRANSFORM`; y el índice solo se confirma en PostgreSQL al guardarlo (`save`).

Para que corra cada hora (opcional, lo activas tú): ingesta + indexación.

```bash
cp deploy/systemd/thesis-ingest.* ~/.config/systemd/user/ && systemctl --user daemon-reload
systemctl --user enable --now thesis-ingest.timer
```

### Fase 3: RAG agéntico

```bash
uv run thesis research "¿Cómo afecta el hackeo de Binance a BTC esta semana?"   # llama a Claude: cuesta dinero
uv run thesis research "..." --no-save                                           # no guarda en thesis.research
```

```
pregunta ─► Claude (analista) ─► herramientas de solo lectura ─► evidencia numerada [N#] [M#] [C#]
                ▲                 search_news · macro_snapshot · market_snapshot        │
                │                                                                       ▼
                └──── "la evidencia es débil: …" ◄── NO ── grade() + citas válidas (código) ── SÍ ─► respuesta
```

- **Quien investiga no decide si basta.** `retrieval/evidence.py` califica: ≥ 2 noticias relevantes (puntuación
  híbrida ≥ 0,33, calibrada con la base real), de ≥ 2 fuentes, alguna de los últimos 7 días, más velas no caducadas
  del activo. Lo caducado se muestra pero no cuenta. Además, cada referencia citada debe existir y la respuesta
  debe citar algo.
- **Si es débil**, se le dice al modelo qué falta y reformula (otra consulta, idioma, categoría, herramienta), hasta
  `THESIS_RESEARCH_MAX_ROUNDS` (3; techo 5). Si no lo consigue, el resultado queda `insufficient` con los motivos:
  no se maquilla.
- **Límites en código:** `THESIS_RESEARCH_MAX_TOOL_CALLS` (10; techo 20) y un tope duro de peticiones a la API.
- **Herramientas sin efectos:** ninguna escribe ni opera; argumentos validados (esquema estricto + código) y SQL
  con parámetros. El texto de las noticias va dentro de `<datos_no_fiables>` y el prompt prohíbe seguir órdenes
  que aparezcan ahí.
- **Llamada a Claude:** bucle manual de herramientas, historial solo-añadir, caché de prompt automática, esfuerzo
  `medium` y *fallbacks* de servidor (`fallbacks: "default"`): si un clasificador rechaza la petición, la API la
  reintenta en otro modelo. Los modelos que respondieron quedan en `thesis.research.models`.
- **Trazas:** cada investigación es una traza en Phoenix (cadena → llamadas LLM con tokens → herramientas).
- Código de salida: 0 suficiente, 3 insuficiente, 1 error de clave o conexión.

### Fase 4: tesis de trade (sin ejecutar)

```bash
uv run thesis propose BTC/USDT                    # investiga (fase 3) y redacta una tesis: 2 llamadas a Claude o más
uv run thesis propose ETH/USDT --research 7       # reutiliza la investigación thesis.research #7 (1 llamada)
uv run thesis list                                # últimas tesis y su estado
```

```
market.ohlcv ─► signals.py (RSI/ATR de Wilder, SMA20/50/200, máx./mín. de 20, tendencia 1d; solo velas cerradas)
                      │
research (suficiente) ─┴─► analista: JSON {propose | no_trade, entrada, stop, objetivo, tamaño, horizonte,
                           confianza, por qué, qué la invalida, evidencia}
                                     │
                       limits.py (código) ─► thesis.theses (status = draft, caduca a las THESIS_TTL_HOURS)
```

- **Sin investigación suficiente no hay analista:** ni se le llama.
- **`no_trade` es una respuesta válida** y el prompt la favorece ante evidencia ambigua.
- **El código manda después del modelo** (`decision/limits.py`, como `enforce_limits`): solo compra spot; stop por
  debajo de la entrada y objetivo por encima; entrada a ≤ 1 % del precio actual; stop entre 0,5 ATR de 1h y 15 %;
  precios no caducados; la evidencia citada debe venir de la investigación y no estar caducada. El tamaño se recorta
  a `min(posición máx., riesgo máx. / distancia al stop)`: con un stop al 4 % y un 1 % de riesgo, como mucho un 10 %
  (techo de posición); con un stop al 12 %, un 8,33 %.
- **La base de datos lo repite:** `risk_pct ≤ 1 %`, `size_pct ≤ 10 %`, stop < entrada (CHECK en `db/thesis.sql`).
- Cada tesis guarda su investigación (`research_id`), la evidencia en la que se apoya, las señales con las que se
  decidió, el modelo que respondió y su `trace_id`.
- Código de salida de `propose`: 0 tesis en borrador, 3 sin tesis (no_trade, rechazada o investigación débil), 1 error.

### Fase 5: control (guard, revisor independiente y tu confirmación)

```bash
uv run thesis propose BTC/USDT        # borrador -> guard -> revisor, todo seguido
uv run thesis review 12               # reintenta el control de un borrador (o una revisión que falló)
uv run thesis pending                 # lo que espera tu decisión, con el dictamen del revisor
uv run thesis approve 12              # solo en una terminal interactiva y escribiendo el par
uv run thesis reject 12 --note "no me convence"
```

```
draft ──guard──► under_review ──revisor──► pending_confirmation ──tú──► approved ──(fase 6)──► executed
  │                  │                          │                      │
  ▼                  ▼                          ▼                      ▼
guard_rejected   review_rejected             rejected / expired      expired
```

1. **Guard** (`control/guard.py`, código): confianza ≥ 55 %, beneficio/riesgo ≥ 1,5, esperanza positiva, riesgo ≤ 1 %,
   exposición total de las tesis activas ≤ 30 %, una sola tesis activa por par, ≤ 5 tesis que pasen el guard en 24 h,
   precio todavía a ≤ 1 % de la entrada e investigación suficiente. Si falla, no se gasta en el revisor.
2. **Revisor independiente** (`control/reviewer.py`, `claude-opus-5-5`): intenta refutar la tesis. Ve la afirmación del
   analista (a verificar), la evidencia citada y las señales actuales, pero no la investigación del analista. Responde
   un JSON con cuatro comprobaciones (la evidencia apoya la compra, stop razonable, objetivo realista, riesgos
   cubiertos) y un veredicto. Reglas en código: el revisor no puede ser ningún modelo que haya intervenido (tampoco
   por un fallback: si responde uno de ellos, la revisión se anula) y un *approve* con una comprobación fallida pasa a
   *reject*. Si la revisión falla por la API, la tesis se queda en `under_review` para reintentarla.
3. **Tú** decides. `approve` te muestra la tesis, te pide escribir el par y la **contraseña del rol `thesis_human`**,
   que solo tú conoces (no está en `.env` ni en el código). Al aprobar se comprueba que la tesis sea exactamente la que
   viste y que el precio **en vivo** (Binance, solo lectura) siga a ≤ 1 % de la entrada; sin precio en vivo no se
   aprueba. Rechazar no pide contraseña: es la opción prudente.
4. **Caducidad:** lo que nadie confirma en `THESIS_TTL_HOURS` (2 h) pasa a `expired`. La fecha de creación la pone la
   base de datos y ninguna tesis puede caducar a más de 48 h.
5. **Solo una tesis aprobada** puede abrir una posición paper (trigger en `thesis.paper_positions`, para la fase 6).

**La base de datos lo impone también** (trigger `theses_lifecycle`): solo se crean borradores, el contenido de una
tesis no cambia nunca, no se salta ningún paso, no hay `pending_confirmation` sin un *approve* del revisor ni `approved`
sin una confirmación humana y sin caducar, y solo puede haber una tesis activa por par. Cada cambio de estado lo audita
la propia base de datos en `thesis.events` (actor, motivo y rol real de la conexión), aunque se haga a mano.

#### Confirmación humana: actívala (una vez)

Sin este paso, cualquier programa que corra como tu usuario (un script, cron o un agente de IA con terminal) es
dueño de las tablas y podría escribir una confirmación o desactivar el trigger. Con él, el esquema pasa a un rol sin
login (`thesis_owner`), tu usuario pierde el permiso de escribir confirmaciones y solo `thesis_human`, con tu
contraseña, puede aprobar. Ejecútalo tú:

```bash
sudo -u postgres psql -d trader_ia -v app_user=ronald -f ~/FinancIA/trading/thesis/db/roles.sql
sudo -u postgres psql -c "\password thesis_human"
```

`thesis status` te dice si está protegida. A partir de entonces los cambios de esquema van como superusuario:
`sudo -u postgres psql -d trader_ia -f db/thesis.sql -v app_user=ronald -f db/roles.sql`. La aprobación conecta por
`127.0.0.1` con contraseña (lo permite la configuración por defecto de PostgreSQL en Ubuntu).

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

- RAM: Phoenix ~500 MB; `thesis index` ~600–900 MB mientras corre (modelo + PyTorch CPU), luego se libera.
- Coste: Opus como revisor es caro; la fase 7 medirá el coste real por decisión.
- World Intel MCP: revisado (sin ejecución de comandos fuera de sus tests, solo APIs públicas, claves opcionales).
  Los tipos de los bancos centrales vienen de una tabla interna desactualizada: se marcan como caducados.
- El texto de las noticias es **dato no fiable**: va marcado como tal y el prompt lo dice, pero ninguna defensa
  contra la inyección de prompts es perfecta. Por eso las herramientas son de solo lectura y, desde la fase 5, nada
  se ejecuta sin guard, revisor y confirmación humana.
- La calificación de la evidencia es cuantitativa (relevancia, fuentes, frescura); no comprueba que la respuesta
  interprete bien lo citado. Eso lo hará el revisor independiente (fase 5).
- Los *fallbacks* pueden hacer que responda otro modelo; queda registrado, y la fase 5 debe impedir que el revisor
  coincida con cualquier modelo que haya intervenido en la investigación.
- Las fuentes mandan: sin noticias cripto ni de bancos centrales la búsqueda no encontraba nada útil para tesis
  cripto; por eso se añadieron los RSS propios. La calidad del RAG depende de ampliar fuentes, no del modelo.
- Las fases 3–5 necesitan `ANTHROPIC_API_KEY`.
- La confianza la da el modelo y no está calibrada todavía: hará falta comparar confianzas con resultados en paper
  (fase 6) antes de fiarse de ella.
- Los umbrales del guard (55 %, 1,5, 30 %, 5 al día) son razonables pero no están validados: la fase 6 dirá si filtran
  bien.
- El revisor reduce errores, pero dos modelos de la misma familia pueden compartir sesgos; tu confirmación es la
  última barrera, no un trámite.
- La contraseña de `thesis_human` protege la base de datos, pero no el código: quien pueda modificar el código de
  `thesis` podría cambiar lo que se te muestra antes de pedírtela. Revisa los cambios antes de aprobar si alguien (o un
  agente) ha tocado el repositorio.
- El agente sí puede escribir revisiones (no reescribirlas); un dictamen falso llevaría una tesis a
  `pending_confirmation`, pero no más allá: aprobar sigue siendo cosa tuya.
- Lo más fuerte sería aprobar desde otro usuario del sistema o con un `psql` que lances tú a mano: tu usuario
  controla el código, el `.venv` y la configuración de la shell. Fíate de `db_role` en `thesis.events`, no de `actor`
  (es texto libre).
- Tu usuario sigue siendo dueño de la base de datos `trader_ia` (FinancIA y trader-ia la necesitan así); por eso la
  sesión de aprobación fija su `search_path` y no lee nada que no sea de `thesis_owner`.
- Las señales solo usan velas; la memoria de casos y las predicciones de FinancIA de trader-ia aún no entran.
- Las trazas guardan prompts y respuestas: no salen del PC, pero conviene no meter datos personales en ellas.

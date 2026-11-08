# Seguridad

## Solo simulación

- Freqtrade corre con `dry_run: true` y claves de exchange vacías: usa solo datos públicos de Binance.
- `trading/agents` se niega a arrancar si `TRADING_MODE` no es `paper`.
- **Ningún componente puede operar con dinero real.** Pasar a real exige que el dueño del proyecto cambie
  la configuración a mano, con claves sin permiso de retiro. Ningún agente lo hace.

## La IA no ejecuta

- Los modelos solo emiten **votos** en [-1, 1]. Las órdenes las decide código determinista:
  el consenso (`trader/consensus.py`) y la capa de riesgo (`trader/risk_gate.py`).
- La herramienta `get_trading_status` del agente abre la base en **modo solo lectura**.

## Falla cerrado

Ante cualquier duda, no se compra:

| Situación | Resultado |
|---|---|
| Sin voto de la memoria de casos (sin base de datos o pocos casos) o por debajo de su umbral | No se compra |
| Filtro local por HTTP (opcional) caído, más lento de 30 s o inválido | Se ignora: pesa 0 |
| Excepción en `confirm_trade_entry` o `custom_stake_amount` | No se compra / tamaño 0 (Freqtrade compraría por defecto) |
| VaR o pesos ausentes, NaN o con más de 48h | Tamaño 0 |
| Libro de órdenes no disponible o deslizamiento no medible | No se compra |
| Pérdida del día ≥ 2% (realizada + abierta) o exposición > 30% | No se compra |
| Voto de una fuente desconocida, fuera de rango o con peso negativo | Se descarta |

Cada regla tiene su test en `trading/trader-ia/tests/`.

## Secretos

- `ANTHROPIC_API_KEY` y cualquier otra clave van en archivos `.env` locales, ignorados por git.
- PostgreSQL usa el socket local con el usuario del sistema: no hay contraseñas de base de datos en el repo.
- Los servicios locales (filtro de IA, jevify, llama.cpp) escuchan solo en `127.0.0.1`.
- Los modelos de IA (varios GB) no se versionan; los paquetes nuevos se revisan antes de instalarse
  (origen, licencia, hash y código).

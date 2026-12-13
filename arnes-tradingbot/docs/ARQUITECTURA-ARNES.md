# Arquitectura del arnes

Un **arnes** es todo lo que rodea al modelo de IA: reglas, permisos, herramientas, memoria, pruebas y servicios. La idea de este proyecto es que **el arnes sea el que manda**: cualquier modelo, presente o futuro, opera dentro de el, y el bot sigue funcionando aunque no haya ningun modelo disponible.

## Capas
```
┌─────────────────────────────────────────────────────────────────┐
│ C5  DUENO: aprueba contrato, limites, estrategias, dinero real  │
├─────────────────────────────────────────────────────────────────┤
│ C4  MODELOS (opcionales, intercambiables)                       │
│     investigan, programan, prueban, reportan; jueces solo vetan │
│     -> se comunican por ARCHIVOS y COMANDOS, nunca por la API   │
│        de ordenes                                               │
├─────────────────────────────────────────────────────────────────┤
│ C3  VERIFICACION: preflight, pruebas, protocolo en git,         │
│     validacion (DSR, PBO, walk-forward, Monte Carlo), escéptico │
├─────────────────────────────────────────────────────────────────┤
│ C2  CONTRATO Y LIMITES BLOQUEADOS (hash sha256 + inmutables)    │
├─────────────────────────────────────────────────────────────────┤
│ C1  BOT DETERMINISTA (siempre encendido)                        │
│     datos -> filtro previo -> estrategia -> gestor de riesgo    │
│     -> orden idempotente -> conciliacion con el broker          │
│     + vigilante (watchdog) + alertas Telegram + KILL            │
├─────────────────────────────────────────────────────────────────┤
│ C0  BROKER/EXCHANGE: stop-loss residente en el servidor         │
└─────────────────────────────────────────────────────────────────┘
```

**Regla de dependencia:** cada capa funciona aunque falle la de arriba.
- Sin modelo, el bot opera igual (C1 a C2).
- Sin el bot (corte de luz), los stop-loss siguen activos en el broker (C0).
- Sin dueno, nada nuevo se aprueba, pero lo aprobado sigue funcionando dentro de sus limites.

## Por que el modelo no puede "hacer algo incorrecto"
| Riesgo | Barrera (en codigo, no en el prompt) |
|---|---|
| El modelo quiere enviar una orden | No tiene acceso a la API de ordenes; los conectores MCP solo tienen claves de simulacion y sin herramientas de ordenes |
| El modelo edita los limites | Archivos de root, inmutables y con hash: el bot no arranca si cambian |
| El modelo activa el dinero real | `modo_permitido` sin `live`; el codigo rechaza `live`. Las claves reales viven en otra cuenta del sistema |
| El modelo sobreajusta una estrategia | Protocolo en git antes de correr; todos los intentos cuentan para DSR y PBO; umbrales cerrados |
| El modelo "aprende" algo malo | Las lecciones se guardan como `propuesta`; las acepta el dueno; nunca cambian reglas |
| Inyeccion de instrucciones (web, documentos) | El contenido externo es informacion, no instrucciones; datos resumidos por codigo antes de llegar al modelo |
| Se acaba la cuota o cae el proveedor | El bot no depende del modelo. Los jueces tienen tiempo limite y, si no responden, sigue la estrategia validada |

## Interfaz entre los modelos y el sistema (independiente del modelo)
Cualquier modelo se conecta igual, porque la interfaz son **comandos y archivos**:
- **Comandos (`just`):** `preflight`, `test`, `lint`, `tipos`, `backtest`, `validar`, `datos-*`. Cada uno imprime un resumen corto y deja el detalle en `logs/`.
- **Lectura:** `ESTADO-FASES.md`, el contrato, el vault (indices `00-MOCs/`) y los informes en `reports/`.
- **Escritura permitida:** codigo y pruebas en `src/` y `tests/`, informes en `reports/`, protocolos en `research/`, y notas `propuesta` en el vault.
- **Prohibido:** archivos protegidos, `.env`, APIs de ordenes y el modo live.

Cambiar de modelo, de proveedor o de herramienta no cambia ninguna garantia, porque las garantias estan en C1 a C3.

## Siempre encendido (fase 10; plantillas en `plantillas/servicios/`)
- El bot corre como **servicio del sistema**: arranca al encender y se reinicia solo si falla.
- Al arrancar: preflight, conciliacion con el broker (posiciones y ordenes abiertas) y recien despues opera.
- Un **vigilante** independiente revisa cada minuto el latido (*heartbeat*) del bot y alerta por Telegram si se detiene.
- **Cortes de luz:** nada depende de un cierre ordenado. El diario se escribe con fsync, la base de datos esta en modo WAL y los stops estan en el broker.

## Estado real de este proyecto (2026-12-13)
- **Construido:** C0, C2, C3 y las partes de C1 necesarias para backtest (datos, estrategia, gestor de riesgo, motor). Tambien C4 con Claude Code y tres subagentes.
- **Pendiente (fase 10):** el servicio en vivo, el vigilante, la conciliacion con el broker y las alertas activas.

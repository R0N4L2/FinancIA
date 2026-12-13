# FinancIA: arnes para un trading bot con IA, seguro por diseno

> **Solo simulacion** (paper y testnet) hasta una autorizacion escrita del dueno. **No existe garantia de ganancias.** Los resultados publicados son backtests y no predicen el futuro.

Este repositorio documenta **como se construyo** un trading bot con ayuda de IA y entrega el **arnes**: reglas, arquitectura, plantillas y procedimientos para que **cualquier modelo de IA, en cualquier computador, local o en la nube**, trabaje en el bot sin poder salirse del marco permitido.

## La idea en una frase
**El codigo manda y el modelo propone.**
- Las ordenes las genera solo codigo determinista con un gestor de riesgo.
- Los limites viven en archivos bloqueados con hash.
- El modelo investiga, programa y reporta.
- El bot sigue funcionando aunque no haya ningun modelo disponible.

## Contenido
| Archivo | Para que |
|---|---|
| [`AGENTS.md`](AGENTS.md) | **Reglas para cualquier agente de IA.** Estandar abierto, menos de 200 lineas |
| [`docs/COMO-SE-GENERO-EL-TRADINGBOT.md`](docs/COMO-SE-GENERO-EL-TRADINGBOT.md) | Historia, fases, contrato, resultados honestos y lecciones |
| [`docs/ARQUITECTURA-ARNES.md`](docs/ARQUITECTURA-ARNES.md) | Capas del sistema y por que el modelo no puede hacer algo indebido |
| [`docs/PORTABILIDAD.md`](docs/PORTABILIDAD.md) | Linux, macOS, Windows (WSL2), nube; equipos chicos y grandes |
| [`docs/CICLO-DE-MEJORA.md`](docs/CICLO-DE-MEJORA.md) | Como mejora el sistema sin sobreajustarse y con aprobacion humana |
| `plantillas/config/` | Limites de riesgo de ejemplo |
| `plantillas/scripts/` | `preflight.sh` (chequeo previo unico) y `verificar_contrato.sh` |
| `plantillas/servicios/` | systemd: bot siempre encendido y vigilante cada minuto |
| `plantillas/agentes/` | Subagentes `lector`, `implementador` y `esceptico` |
| `plantillas/research/` | Ejemplo de protocolo de validacion declarado antes de correr |

## Como usarlo con tu herramienta de IA
- **Cualquier agente compatible con `AGENTS.md`:** abre el proyecto y el agente lo lee.
- **Claude Code:** en tu copia, crea un `CLAUDE.md` con una sola linea, `@AGENTS.md`. Copia `plantillas/agentes/*.md` a la carpeta de agentes. Bloquea `CLAUDE.md` y la configuracion de permisos.
- **Otras herramientas:** apunta su archivo de instrucciones a `AGENTS.md`.
- **Siempre:** el agente corre `scripts/preflight.sh` antes de trabajar. Si falla, se detiene.

## Estado del proyecto (2026-12-13)
| Fase | Estado |
|---|---|
| 00-04: reglas, equipo, claves de simulacion, contrato aprobado | completadas (la 02 se omitio) |
| 05: motor, datos, backtest y validacion estadistica | en curso |
| 06-09: jueces LLM y ML (opcionales, con enmienda) | pendientes |
| 10: paper en vivo, vigilante, alertas y dashboard | pendiente |
| 11: dinero real | **bloqueado** |

## Seguridad
- **No subas nunca** `.env`, claves, IDs de cuenta ni datos personales. El `.gitignore` los excluye, pero revisa antes de cada commit.
- Las claves de dinero real **nunca** van en la misma cuenta del sistema que el bot de simulacion ni en ninguna sesion de agente.
- Si una clave se expone (por ejemplo, pegada en un chat), se considera quemada y se rota.

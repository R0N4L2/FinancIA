# Portabilidad: cualquier computador, local o en la nube

## Requisitos minimos
- **Python 3.12 o mas nuevo**, con [uv](https://docs.astral.sh/uv/) para fijar versiones exactas (`uv.lock`).
- **git** y **just**, que es opcional (`scripts/` funciona sin el).
- **Disco:** unos 100 MB de datos historicos por cada 10 anos de velas de 5 min de unos pocos simbolos (Parquet).
- **RAM:** con 8 GB alcanza, siguiendo las reglas de recursos de abajo.

## Perfiles de equipo
| Perfil | Ejemplo | Ajustes |
|---|---|---|
| **Chico** | 2 nucleos, 8 GB, sin GPU (el equipo original) | Un proceso pesado a la vez; `nice`; `POLARS_MAX_THREADS=2`; revisar `free -h` antes de un backtest; sin modelos locales; dashboard como HTML estatico |
| **Mediano** | 4 a 8 nucleos, 16 a 32 GB | Validaciones en paralelo por mercado; dashboard interactivo opcional (con enmienda) |
| **Grande o nube** | VM con 8+ nucleos | Busquedas de parametros mas amplias. **Ojo:** mas intentos implican un DSR mas exigente; el computo no reemplaza la validacion |

El codigo no cambia entre perfiles. Solo cambian los limites de hilos y cuantos procesos corren a la vez.

## Sistemas operativos
| Sistema | Servicio siempre encendido | Bloqueo de archivos protegidos |
|---|---|---|
| **Linux** | `systemd` (ver `plantillas/servicios/`) | `chown root:root`, `chmod 644`, `chattr +i` |
| **macOS** | `launchd` (plist en `~/Library/LaunchAgents`) | `chown root:wheel`, `chmod 644`, `chflags schg` |
| **Windows** | **WSL2** con Ubuntu y systemd (recomendado) o el Programador de tareas | Dentro de WSL2, igual que Linux |

En todos los casos, **el hash sha256** de los limites y del contrato es la barrera que no depende del sistema: el bot no arranca si no coincide.

## Local, nube o ambos
| Donde | Que corre | Claves |
|---|---|---|
| **Equipo local** (recomendado para operar) | El bot en paper, el vigilante, los datos y el agente de IA | Claves de simulacion en `~/.config/trading/.env` (600), que el agente nunca lee |
| **VM en la nube** | Igual que local, si se quiere mas disponibilidad | Igual que local; puertos solo en `127.0.0.1`; acceso por SSH con llave o VPN |
| **Sesion de agente en la nube** (Claude Code web, Codex cloud, etc.) | Investigacion, codigo, pruebas y backtests con datos publicos | **Ninguna.** La nube recibe el repositorio sin `.env` |
| **Dinero real** (solo con autorizacion escrita) | El bot live, en una cuenta del sistema separada | Las claves reales nunca entran en la cuenta del bot de simulacion ni en ninguna sesion de agente |

Flujo tipico **nube ↔ local**:
1. En la nube, el agente propone y prueba cambios en una rama de git, con datos publicos y sin claves.
2. Se abre un pull request y el dueno lo revisa.
3. En el equipo local: `git pull`, `just preflight` y despues reiniciar el servicio.

Asi el modelo puede mejorar el sistema desde cualquier lugar, pero lo que opera es siempre codigo revisado y verificado en la maquina del dueno.

## Instalacion en un equipo nuevo (resumen)
1. Clonar el repositorio del bot e instalar las dependencias: `uv sync --frozen`.
2. Crear `config/risk_limits.yaml` desde la plantilla y generar su hash. El dueno los bloquea.
3. Guardar las claves de simulacion con un script que las pida sin mostrarlas, en una terminal aparte.
4. Descargar los datos historicos (`just datos-crypto ...`, `just datos-acciones ...`).
5. Correr `just preflight`. Solo si esta en verde: instalar el servicio (fase 10).

## Que NO es portable a proposito
- **Las claves:** cada equipo tiene las suyas, guardadas localmente.
- **Los bloqueos de archivos:** los aplica el dueno en cada equipo.
- **La autorizacion de dinero real:** es una decision del dueno, no una configuracion.

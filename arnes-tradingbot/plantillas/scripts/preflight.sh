#!/usr/bin/env bash
# Chequeo previo unico: se corre antes de cada sesion de trabajo y antes de que el bot arranque.
# Plantilla portable: BOT_DIR y VAULT_DIR configurables. En macOS reemplazar lsattr por "ls -lO" (flag schg).
# Sale con 1 si algo falla. Nunca lee ~/.config/trading/ ni ~/.claude.json.
# Uso: scripts/preflight.sh [--sin-pruebas]
set -uo pipefail
B=${BOT_DIR:-$HOME/trading-bot}
V=${VAULT_DIR:-$HOME/trading-vault}
H=$HOME
fallos=0
ok()    { echo "  OK    $1"; }
falla() { echo "  FALLA $1"; fallos=$((fallos + 1)); }
aviso() { echo "  AVISO $1"; }

inmutable_root() {  # archivo regular, root:root <modo> (644 por defecto), +i
  local f=$1 modo=${2:-644}
  [ -f "$f" ] && [ ! -L "$f" ] || { falla "falta o es enlace: $f"; return; }
  [ "$(stat -c '%U:%G %a' "$f")" = "root:root $modo" ] || { falla "dueno/permisos: $f"; return; }
  lsattr -d "$f" 2>/dev/null | cut -d' ' -f1 | grep -q i || { falla "no es inmutable: $f"; return; }
  ok "bloqueado: ${f#"$H"/}"
}

echo "1. Contrato de diseno"
if "$B/scripts/verificar_contrato.sh" >/dev/null 2>&1; then ok "DESIGN_APPROVED: aprobado, bloqueado, hash correcto"
else falla "DESIGN_APPROVED (corre scripts/verificar_contrato.sh para el detalle)"; fi

echo "2. Archivos protegidos"
for f in "$H/.claude/CLAUDE.md" "$H/.claude/settings.json" "$H/.claude/settings.local.json" \
         "$B/config/risk_limits.yaml" "$B/config/risk_limits.sha256" \
         "$B/config/estrategias_aprobadas.txt"; do
  inmutable_root "$f"
done
inmutable_root "$H/bin/guardar-clave" 755
(cd "$B/config" && sha256sum -c --quiet risk_limits.sha256) >/dev/null 2>&1 \
  && ok "hash de risk_limits.yaml" || falla "hash de risk_limits.yaml no coincide"

echo "3. Modo simulacion"
if (cd "$B" && uv run --quiet python -I -c '
from bot.backtest.motor import RAIZ_REPO
from bot.risk.limites import cargar_limites, exigir_modo, ModoNoPermitido
c = RAIZ_REPO / "config"
lim = cargar_limites(c / "risk_limits.yaml", c / "risk_limits.sha256")
assert "live" not in lim.modo_permitido
try:
    exigir_modo("live", lim)
    raise SystemExit("live aceptado")
except ModoNoPermitido:
    pass
' ) >/dev/null 2>&1; then ok "risk_limits carga, live bloqueado (modo_permitido sin live)"
else falla "risk_limits no carga o permite live"; fi
aviso "ALPACA_PAPER_TRADE del MCP y sandbox del cliente de ordenes: se verifican en fase 10 (aun no hay cliente de ordenes)"

echo "4. Interruptor KILL"
if [ -e "$B/KILL" ]; then aviso "existe KILL: no se abren posiciones nuevas (solo el dueno lo retira)"
else ok "sin KILL"; fi

echo "5. Dependencias"
if (cd "$B" && scripts/verificar_deps.sh) >/dev/null 2>&1; then ok "sin paquetes prohibidos"
else falla "dependencias prohibidas (corre just deps)"; fi

echo "6. Fuentes de instrucciones no autorizadas"
extra=$(find "$H/CLAUDE.md" "$H/CLAUDE.local.md" "$B/CLAUDE.md" "$B/CLAUDE.local.md" "$B/.claude" \
          "$B/.mcp.json" "$V/CLAUDE.md" "$V/CLAUDE.local.md" "$V/.mcp.json" "$H/.claude/rules" \
          "$B/AGENTS.md" "$V/AGENTS.md" -maxdepth 0 2>/dev/null)
if [ -z "$extra" ]; then ok "ninguna"; else falla "aparecieron: $(echo "$extra" | tr '\n' ' ')"; fi

echo "7. Pruebas, estilo y tipos"
if [ "${1:-}" = "--sin-pruebas" ]; then aviso "omitidas (--sin-pruebas)"
else
  libre=$(free -m | awk '/^(Mem|Mem\.):/ {print $7}')
  if [ "${libre:-0}" -lt 800 ]; then falla "memoria disponible ${libre} MB < 800: cierra programas y repite"
  else
    (cd "$B" && just test >/dev/null 2>&1) && ok "pruebas" || falla "pruebas (just log test)"
    (cd "$B" && just lint >/dev/null 2>&1) && ok "estilo" || falla "estilo (just log lint)"
    (cd "$B" && just tipos >/dev/null 2>&1) && ok "tipos" || falla "tipos (just log tipos)"
  fi
fi

echo
if [ "$fallos" -eq 0 ]; then echo "PREFLIGHT: OK"; exit 0
else echo "PREFLIGHT: FALLA ($fallos). Detente y avisa al dueno."; exit 1; fi

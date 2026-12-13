#!/usr/bin/env bash
# Verifica el contrato de diseno aprobado. Sale distinto de 0 si algo falla.
# Lo usan la fase 05 antes de escribir codigo, las fases 10 y 11, y el bot al arrancar.
set -uo pipefail
V=${VAULT_DIR:-$HOME/trading-vault}
E=$V/ESTADO-FASES.md
fallo() { echo "contrato de diseno: FALLA - $1" >&2; exit 1; }

grep -q '^| 04 | completada' "$E" || fallo "fase 04 no completada en ESTADO-FASES.md"
for f in "$V/DESIGN_APPROVED.md" "$V/DESIGN_APPROVED.sha256"; do
  [ -f "$f" ] && [ ! -L "$f" ] || fallo "falta o es enlace: $f"
  [ "$(stat -c '%U:%G %a' "$f")" = "root:root 644" ] || fallo "dueno/permisos incorrectos: $f"
  lsattr -d "$f" 2>/dev/null | cut -d' ' -f1 | grep -q i || fallo "no es inmutable: $f"
done
(cd "$V" && sha256sum -c --quiet DESIGN_APPROVED.sha256) >/dev/null 2>&1 || fallo "el hash no coincide"
head -n 12 "$V/DESIGN_APPROVED.md" | grep -q '^estado: aprobado$' || fallo "falta 'estado: aprobado'"
head -n 12 "$V/DESIGN_APPROVED.md" | grep -q '^aprobado_por: ' || fallo "falta 'aprobado_por:'"
echo "contrato de diseno: OK"

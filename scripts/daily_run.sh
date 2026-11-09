#!/usr/bin/env bash
# Corrida diaria de FinancIA en Linux (equivalente a daily_run.bat): histórico -> KPIs -> predicciones.
# Todo queda en el esquema `financia` del PostgreSQL local. Lo lanza el timer de systemd financia-daily.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
status=0
for step in backfill_historical compute_kpis log_predictions evaluate_predictions; do
  "$PY" "scripts/$step.py" || { echo "falló $step"; status=1; }
done
exit $status

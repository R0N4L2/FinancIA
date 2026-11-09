"""Planificador de tareas para Docker: lo mismo que los timers de systemd, en un solo contenedor.

- Cada hora (:03 UTC): velas nuevas -> PostgreSQL, histórico de FinancIA y memoria de casos.
- Cada día (00:20 UTC): GARCH, VaR Monte Carlo y pesos de cartera.
- Cada domingo (23:30 UTC): informe semanal del A/B (user_data/reports/).
Si un paso falla, se saltan los siguientes de esa tarea (dependen de él) pero el planificador sigue.
Al arrancar corre todas las tareas una vez (como `Persistent=true` de systemd): si el PC estuvo apagado,
los datos y el riesgo se ponen al día enseguida en vez de esperar al próximo horario.

Uso: python -m trader.scheduler
"""
import logging
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

log = logging.getLogger("scheduler")

FT = ["freqtrade"]
JOBS_DEF = [
    ("datos", 3, None, [
        FT + ["download-data", "--userdir", "user_data", "-c", "user_data/config.json",
              "--timeframes", "1h", "4h", "1d", "--timerange", "20231201-"],  # solo baja lo que falta
        ["python", "db/load_ohlcv.py"],
        ["python", "-m", "trader.bridges.history"],
        ["python", "-m", "trader.memory.cases", "build"],
    ]),
    ("riesgo", 20, 0, [["python", "-m", "trader.jobs", "risk"]]),
]
WEEKLY_DEF = [
    ("informe", 30, 23, 6, [["python", "-m", "trader.report"]]),   # domingos 23:30 UTC
]


@dataclass(frozen=True)
class Job:
    name: str
    minute: int
    hour: int | None = None          # None = cada hora
    steps: list[list[str]] = field(default_factory=list)
    weekday: int | None = None       # None = cada día (si hay hora); 6 = domingo


JOBS = [Job(n, m, h, s) for n, m, h, s in JOBS_DEF] + [Job(n, m, h, s, wd) for n, m, h, wd, s in WEEKLY_DEF]


def next_run(now: datetime, minute: int, hour: int | None = None, weekday: int | None = None) -> datetime:
    """Próxima ejecución estrictamente posterior a `now` (UTC). weekday: 0 = lunes ... 6 = domingo."""
    t = now.replace(minute=minute, second=0, microsecond=0)
    if hour is None:
        return t if t > now else t + timedelta(hours=1)
    t = t.replace(hour=hour)
    if weekday is None:
        return t if t > now else t + timedelta(days=1)
    t += timedelta(days=(weekday - t.weekday()) % 7)
    return t if t > now else t + timedelta(days=7)


def _run(cmd: list[str]) -> int:
    return subprocess.run(cmd, check=False).returncode


def run_job(job: Job, runner: Callable[[list[str]], int] = _run) -> bool:
    for cmd in job.steps:
        code = runner(cmd)
        if code != 0:
            log.error("%s: falló %s (código %s); se saltan los pasos siguientes", job.name, " ".join(cmd), code)
            return False
    log.info("%s: terminado", job.name)
    return True


def catch_up(jobs: list[Job], runner: Callable[[list[str]], int] = _run) -> None:
    """Pone al día las tareas de datos y riesgo al arrancar (idempotentes). El informe semanal no: sale en su día."""
    for j in jobs:
        if j.weekday is None:
            run_job(j, runner)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    catch_up(JOBS)
    pending = {j.name: next_run(datetime.now(timezone.utc), j.minute, j.hour, j.weekday) for j in JOBS}
    for j in JOBS:
        log.info("%s: próxima ejecución %s", j.name, pending[j.name].isoformat())
    while True:
        now = datetime.now(timezone.utc)
        for j in JOBS:
            if now >= pending[j.name]:
                run_job(j)
                pending[j.name] = next_run(datetime.now(timezone.utc), j.minute, j.hour, j.weekday)
        time.sleep(20)


if __name__ == "__main__":
    main()
